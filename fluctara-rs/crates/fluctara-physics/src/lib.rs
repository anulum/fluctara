// SCPN physics — UPDE Kuramoto integrator, L16 closure, SEC functional.
// Ported from backfire-physics during Fluctara migration.

pub fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn version_is_set() {
        assert!(!version().is_empty());
    }
}
