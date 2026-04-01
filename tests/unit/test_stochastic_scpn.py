# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest
from fluctara.scpn.bridge import StochasticSCPNBridge, HAS_RUST

@pytest.mark.skipif(not HAS_RUST, reason="Rust engine not available")
def test_stochastic_scpn_initialization():
    bridge = StochasticSCPNBridge(num_oscillators=16, bit_len=1024, dt=0.01)
    assert len(bridge.theta) == 16
    assert bridge.step_count == 0

@pytest.mark.skipif(not HAS_RUST, reason="Rust engine not available")
def test_stochastic_scpn_step():
    bridge = StochasticSCPNBridge(num_oscillators=16, bit_len=1024, dt=0.01)
    initial_phases = list(bridge.theta)
    
    # Run 10 steps
    snap = bridge.step(10)
    
    assert snap.step_count == 10
    assert len(snap.theta) == 16
    assert snap.r_global >= 0.0 and snap.r_global <= 1.0
    
    # Phases should have changed (unless omegas and coupling somehow perfectly cancel, which is highly unlikely)
    changed = any(abs(a - b) > 1e-6 for a, b in zip(initial_phases, snap.theta))
    assert changed, "Phases did not evolve during stochastic integration"

@pytest.mark.skipif(not HAS_RUST, reason="Rust engine not available")
def test_stochastic_scpn_massive_swarm():
    # Test that we can instantiate and run a massive 1000-node swarm effortlessly
    bridge = StochasticSCPNBridge(num_oscillators=1000, bit_len=256, dt=0.01)
    snap = bridge.step(1)
    assert len(snap.theta) == 1000
    assert snap.step_count == 1
