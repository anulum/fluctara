// Audio synthesis engine — binaural, isochronic, carriers, spatial mixing.
// Ported from CCW Python audio generation during Fluctara migration.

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
