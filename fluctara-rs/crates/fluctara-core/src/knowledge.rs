// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Ground Truth Store (RAG Interface)

//! The retrieval boundary the coherence scorer checks claims against.
//!
//! [`GroundTruthStore`] is the whole contract: a query in, optional context
//! out. Two implementations ship here — an in-memory keyword match for tests
//! and a delegating wrapper the PyO3 layer uses to call back into Python — and
//! a real deployment is expected to supply its own.
//!
//! What "ground truth" names is whatever the backend returns. Nothing in this
//! module verifies it, dates it, or records where it came from.

use std::collections::HashMap;

/// Trait for ground truth retrieval backends.
pub trait GroundTruthStore: Send + Sync {
    /// Retrieve relevant context for the given query.
    /// Returns `None` if no relevant facts are found.
    fn retrieve_context(&self, query: &str) -> Option<String>;
}

/// In-memory keyword-based ground truth store.
///
/// Mirrors `GroundTruthStore` from `knowledge.py:12-56`.
pub struct InMemoryKnowledge {
    facts: HashMap<String, String>,
}

impl Default for InMemoryKnowledge {
    fn default() -> Self {
        let mut facts = HashMap::new();
        facts.insert("sky color".into(), "blue".into());
        facts.insert("scpn layers".into(), "16".into());
        facts.insert("layer 1".into(), "quantum biological".into());
        facts.insert("layer 16".into(), "director".into());
        facts.insert("sec metric".into(), "sustainable ethical coherence".into());
        facts.insert("fluctara limit".into(), "entropy threshold".into());
        facts.insert("vibrana symmetry".into(), "13-fold".into());
        Self { facts }
    }
}

impl InMemoryKnowledge {
    /// Build the store with the built-in demonstration facts.
    ///
    /// Those facts describe Fluctara's own vocabulary and exist so the scorer
    /// has something to retrieve in tests. They are not a knowledge base and a
    /// deployment should use [`Self::with_facts`] or its own implementation of
    /// [`GroundTruthStore`].
    pub fn new() -> Self {
        Self::default()
    }

    /// Build the store from exactly the given facts, with none of the built-in
    /// ones.
    ///
    /// Keys are matched by splitting on whitespace and testing whether the
    /// lowercased query contains any one of the resulting words, so a key with
    /// a common word in it matches far more queries than it looks like it will.
    pub fn with_facts(facts: HashMap<String, String>) -> Self {
        Self { facts }
    }

    /// Insert or replace one fact, with the matching behaviour described on
    /// [`Self::with_facts`].
    pub fn add_fact(&mut self, key: String, value: String) {
        self.facts.insert(key, value);
    }
}

impl GroundTruthStore for InMemoryKnowledge {
    fn retrieve_context(&self, query: &str) -> Option<String> {
        let query_lower = query.to_lowercase();
        let mut context = Vec::new();

        for (key, value) in &self.facts {
            let key_words: Vec<&str> = key.split_whitespace().collect();
            if key_words.iter().any(|w| query_lower.contains(w)) {
                context.push(format!("{key} is {value}"));
            }
        }

        if context.is_empty() {
            None
        } else {
            Some(context.join("; "))
        }
    }
}

/// External ground truth store that calls a function pointer.
///
/// Used by the PyO3 FFI layer to delegate RAG retrieval to Python.
pub struct ExternalKnowledge {
    #[allow(clippy::type_complexity)]
    retrieve_fn: Box<dyn Fn(&str) -> Option<String> + Send + Sync>,
}

impl ExternalKnowledge {
    /// Wrap a retrieval function as a [`GroundTruthStore`].
    ///
    /// The closure is called on whichever thread is scoring, so it must be
    /// `Send + Sync`; when it reaches into Python through PyO3 it is the
    /// caller's responsibility that it acquires the GIL itself. Nothing here
    /// bounds how long it may take, and a slow retrieval stalls the token
    /// stream that is waiting on the score.
    pub fn new(retrieve_fn: impl Fn(&str) -> Option<String> + Send + Sync + 'static) -> Self {
        Self {
            retrieve_fn: Box::new(retrieve_fn),
        }
    }
}

impl GroundTruthStore for ExternalKnowledge {
    fn retrieve_context(&self, query: &str) -> Option<String> {
        (self.retrieve_fn)(query)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_default_facts() {
        let store = InMemoryKnowledge::new();
        let ctx = store.retrieve_context("What color is the sky?");
        assert!(ctx.is_some());
        assert!(ctx.unwrap().contains("blue"));
    }

    #[test]
    fn test_scpn_layers() {
        let store = InMemoryKnowledge::new();
        let ctx = store.retrieve_context("How many SCPN layers?");
        assert!(ctx.is_some());
        assert!(ctx.unwrap().contains("16"));
    }

    #[test]
    fn test_partial_key_match() {
        let store = InMemoryKnowledge::new();
        // "layer" matches key "layer 1" and "layer 16"
        let ctx = store.retrieve_context("what is layer one?");
        assert!(ctx.is_some());
    }

    #[test]
    fn test_truly_no_match() {
        let store = InMemoryKnowledge::new();
        let ctx = store.retrieve_context("xyzzy plugh");
        assert!(ctx.is_none());
    }

    #[test]
    fn test_custom_facts() {
        let mut facts = HashMap::new();
        facts.insert("test key".into(), "test value".into());
        let store = InMemoryKnowledge::with_facts(facts);
        let ctx = store.retrieve_context("test query with key");
        assert!(ctx.is_some());
        assert!(ctx.unwrap().contains("test value"));
    }

    #[test]
    fn test_external_knowledge() {
        let store = ExternalKnowledge::new(|q| {
            if q.contains("sky") {
                Some("sky is blue".into())
            } else {
                None
            }
        });
        assert!(store.retrieve_context("sky color").is_some());
        assert!(store.retrieve_context("unrelated").is_none());
    }
}
