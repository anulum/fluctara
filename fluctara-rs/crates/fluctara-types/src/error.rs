use thiserror::Error;

#[derive(Debug, Error)]
pub enum FluctaraError {
    #[error("configuration error: {0}")]
    Config(String),

    #[error("audio synthesis error: {0}")]
    Audio(String),

    #[error("physics solver diverged at step {step}: {msg}")]
    Divergence { step: usize, msg: String },

    #[error("signal processing error: {0}")]
    Signal(String),
}
