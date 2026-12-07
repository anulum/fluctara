// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Sample sequences across the Python boundary without holding the interpreter

//! Read long sample sequences without holding the interpreter throughout.
//!
//! A binding that copies a long sequence into Rust holds the interpreter lock for the whole
//! copy, and every other Python thread stops for that long. These helpers copy in steps
//! instead. Once a hold has lasted a quarter more
//! than the interpreter's switch interval (`sys.getswitchinterval()`, 5 ms unless changed),
//! the lock is left free for [`HANDOVER`] so that a waiting thread can take it ([`Hold`]
//! explains the quarter). That is about the longest stretch CPython itself lets one Python
//! thread run while another waits.
//!
//! **Reading** ([`Hold::samples`]), by input:
//! - **A list** is read item by item through its own iterator. The items present when
//!   reading began are read, and reading stops early if another thread shortens the list.
//! - **A one-dimensional `float64` or `float32` buffer in this host's byte order** (a NumPy
//!   array or an `array('d')` or `array('f')`) is copied through a memory view, one slice at
//!   a time. While it is viewed, its exporter refuses to resize it. Another thread can still
//!   write into it between two steps, and such a write is seen by the later steps only, as a
//!   Python loop over the buffer would see it. A byte-swapped array is read as any other
//!   sequence.
//! - **Any other sequence** (a tuple, or an array of another type) is read through its own
//!   iterator.
//! - **A string, or an object that is none of these**, is converted exactly as before, in
//!   one hold, and refused where it was refused before.
//!
//! A `float` item is read directly, and any other item through its numeric conversion. So
//! each container gives the same values the earlier one-hold conversion gave. A `float32`
//! target narrows each value with `as f32`, as PyO3's own `f32` conversion does.
//!
//! **Returning** ([`Hold::list`]): a result list is built in one hold, exactly as PyO3's own
//! conversion built it before. A binding that returns a long list therefore still holds the
//! interpreter while it builds that list, as it always did. Building the list in steps would
//! need every slot to hold an object at every hand-over, since another thread can find the
//! list through the garbage collector. Without unsafe code that means writing each slot
//! twice and setting it through one call per item. On the two-socket reference host, that
//! made list-returning calls up to 4.6 % slower than before, pinned to one CPU.

use std::time::{Duration, Instant};

use pyo3::buffer::{Element, PyBuffer};
use pyo3::marker::Ungil;
use pyo3::prelude::*;
use pyo3::types::{PyFloat, PyList, PyMemoryView, PySequence, PySlice, PyString};

/// How long the interpreter is left free at a hand-over, so a waiting thread can take it.
///
/// Releasing and at once retaking the lock does not let a waiting thread in: the releasing
/// thread retakes it before the waiter wakes. Each retake also counts as a switch, which
/// stops the waiter from ever asking for one.
///
/// The releasing thread waits on its own core for this long instead of sleeping, so the core
/// does not go idle at every hand-over. That costs this much processor time per hand-over,
/// and hand-overs happen only while a long copy holds the interpreter.
pub(crate) const HANDOVER: Duration = Duration::from_micros(100);

/// Items handled between two checks of how long the current hold has lasted.
const CHECK_EVERY: usize = 1 << 10;

/// Items copied from a buffer per memory-view slice.
const BUFFER_STEP: usize = 1 << 16;

/// A sample type a binding reads from Python and returns to it.
pub(crate) trait Sample: Element + Copy + Default {
    /// Convert a Python `float` value, as PyO3's conversion for this type does.
    fn from_f64(value: f64) -> Self;
    /// Convert one `float32` buffer item.
    fn from_f32(value: f32) -> Self;
    /// The value of the Python `float` this sample is returned as.
    fn to_f64(self) -> f64;
    /// Convert one item that is not a `float`, through PyO3's own conversion.
    fn extract_item(item: &Bound<'_, PyAny>) -> PyResult<Self>;
    /// Convert a whole object in one hold, through PyO3's own sequence conversion.
    fn extract_all(data: &Bound<'_, PyAny>) -> PyResult<Vec<Self>>;
}

impl Sample for f64 {
    fn from_f64(value: f64) -> Self {
        value
    }
    fn from_f32(value: f32) -> Self {
        Self::from(value)
    }
    fn to_f64(self) -> f64 {
        self
    }
    fn extract_item(item: &Bound<'_, PyAny>) -> PyResult<Self> {
        item.extract()
    }
    fn extract_all(data: &Bound<'_, PyAny>) -> PyResult<Vec<Self>> {
        data.extract()
    }
}

impl Sample for f32 {
    fn from_f64(value: f64) -> Self {
        value as Self
    }
    fn from_f32(value: f32) -> Self {
        value
    }
    fn to_f64(self) -> f64 {
        f64::from(self)
    }
    fn extract_item(item: &Bound<'_, PyAny>) -> PyResult<Self> {
        item.extract()
    }
    fn extract_all(data: &Bound<'_, PyAny>) -> PyResult<Vec<Self>> {
        data.extract()
    }
}

/// The holds of the interpreter during one binding call, handed over once one has lasted a
/// quarter more than a switch interval.
///
/// A thread that has waited a switch interval for the interpreter asks for it, and CPython
/// then hands it straight to that thread when this one releases it. Holding a quarter
/// longer than the interval means the waiting thread has asked by then, so the hand-over
/// does not depend on how fast it wakes.
///
/// A binding makes one `Hold` and passes every copy in and out through it, so the time
/// carries over from one copy to the next: a binding that reads two channels, or returns two
/// lists, never holds the interpreter for two switch intervals in a row. The hold restarts
/// when the binding leaves the interpreter for its computation ([`Hold::detach`]).
///
/// The switch interval is read at the first check, and a short sequence is never checked, so
/// a call on a short block does not read it.
pub(crate) struct Hold<'py> {
    py: Python<'py>,
    limit: Option<Duration>,
    began: Instant,
}

impl<'py> Hold<'py> {
    /// Start timing the interpreter hold of one binding call.
    pub(crate) fn new(py: Python<'py>) -> Self {
        Self {
            py,
            limit: None,
            began: Instant::now(),
        }
    }

    /// Leave the interpreter free for [`HANDOVER`] if the current hold has lasted its limit.
    fn hand_over_if_due(&mut self) -> PyResult<()> {
        let limit = match self.limit {
            Some(limit) => limit,
            None => {
                let seconds: f64 = self
                    .py
                    .import("sys")?
                    .call_method0("getswitchinterval")?
                    .extract()?;
                let limit = Duration::try_from_secs_f64(seconds * 1.25).unwrap_or(Duration::MAX);
                self.limit = Some(limit);
                limit
            }
        };
        if self.began.elapsed() >= limit {
            self.py.detach(|| {
                let until = Instant::now() + HANDOVER;
                while Instant::now() < until {
                    std::hint::spin_loop();
                }
            });
            self.began = Instant::now();
        }
        Ok(())
    }

    /// Run `work` with the interpreter released, then start a new hold.
    pub(crate) fn detach<T, F>(&mut self, work: F) -> T
    where
        F: Ungil + FnOnce() -> T,
        T: Ungil,
    {
        let result = self.py.detach(work);
        self.began = Instant::now();
        result
    }

    /// Read the argument `name` without holding the interpreter for its whole length.
    ///
    /// See the module documentation for what each kind of input is read through, and what a
    /// change made by another thread during the read does. PyO3 adds the note
    /// `while processing '<name>'` to an error raised while it converts an argument; the same
    /// note is added here, so a refused argument raises the same exception, with the same
    /// message and note, as when PyO3 converted it before the call.
    pub(crate) fn samples<T: Sample>(
        &mut self,
        data: &Bound<'py, PyAny>,
        name: &str,
    ) -> PyResult<Vec<T>> {
        self.read(data).inspect_err(|error| {
            let note = format!("while processing '{name}'");
            let _ = error.value(self.py).call_method1("add_note", (note,));
        })
    }

    /// Read `data` as [`Hold::samples`] does, without noting an argument on a refusal.
    fn read<T: Sample>(&mut self, data: &Bound<'py, PyAny>) -> PyResult<Vec<T>> {
        if let Ok(list) = data.cast::<PyList>() {
            return self.read_items(list.len(), list.iter().map(Ok));
        }
        if data.is_instance_of::<PyString>() {
            return T::extract_all(data);
        }
        if let Some(samples) = self.read_buffer(data)? {
            return Ok(samples);
        }
        let Ok(sequence) = data.cast::<PySequence>() else {
            return T::extract_all(data);
        };
        self.read_items(sequence.len()?, sequence.try_iter()?)
    }

    /// Read every item an iterator yields, handing the interpreter over as holds fall due.
    fn read_items<T: Sample>(
        &mut self,
        capacity: usize,
        items: impl Iterator<Item = PyResult<Bound<'py, PyAny>>>,
    ) -> PyResult<Vec<T>> {
        let mut samples = Vec::with_capacity(capacity);
        for item in items {
            samples.push(sample_value(&item?)?);
            if samples.len() % CHECK_EVERY == 0 {
                self.hand_over_if_due()?;
            }
        }
        Ok(samples)
    }

    /// Copy `data` when it is a one-dimensional `float64` or `float32` buffer in this host's
    /// byte order; else `None`.
    fn read_buffer<T: Sample>(&mut self, data: &Bound<'py, PyAny>) -> PyResult<Option<Vec<T>>> {
        if let Ok(buffer) = PyBuffer::<f64>::get(data) {
            if buffer.dimensions() != 1 || !native_byte_order(buffer.format()) {
                return Ok(None);
            }
            return self
                .copy_buffer(data, buffer.item_count(), T::from_f64)
                .map(Some);
        }
        if let Ok(buffer) = PyBuffer::<f32>::get(data) {
            if buffer.dimensions() != 1 || !native_byte_order(buffer.format()) {
                return Ok(None);
            }
            return self
                .copy_buffer(data, buffer.item_count(), T::from_f32)
                .map(Some);
        }
        Ok(None)
    }

    /// Copy a one-dimensional buffer of `E` through memory-view slices into samples of `T`.
    fn copy_buffer<E: Element + Copy + Default, T: Sample>(
        &mut self,
        data: &Bound<'py, PyAny>,
        length: usize,
        convert: fn(E) -> T,
    ) -> PyResult<Vec<T>> {
        let view = PyMemoryView::from(data)?;
        let mut samples = Vec::with_capacity(length);
        let mut step = vec![E::default(); BUFFER_STEP.min(length)];
        let mut start = 0;
        while start < length {
            if start > 0 {
                self.hand_over_if_due()?;
            }
            let end = length.min(start + BUFFER_STEP);
            let slice = PySlice::new(self.py, isize::try_from(start)?, isize::try_from(end)?, 1);
            let part = PyBuffer::<E>::get(&view.get_item(slice)?)?;
            let target = &mut step[..end - start];
            part.copy_to_slice(self.py, target)?;
            samples.extend(target.iter().map(|&value| convert(value)));
            start = end;
        }
        Ok(samples)
    }

    /// Build the Python list of `samples` in one hold, as PyO3's own conversion did.
    ///
    /// Each sample becomes the same `float` the one-hold conversion made. See the module
    /// documentation for why a returned list is not built in steps.
    pub(crate) fn list<T: Sample>(&self, samples: &[T]) -> PyResult<Bound<'py, PyList>> {
        PyList::new(self.py, samples.iter().map(|&value| value.to_f64()))
    }
}

/// Read one sample: a `float` directly, anything else through its numeric conversion.
fn sample_value<T: Sample>(item: &Bound<'_, PyAny>) -> PyResult<T> {
    match item.cast::<PyFloat>() {
        Ok(value) => Ok(T::from_f64(value.value())),
        Err(_) => T::extract_item(item),
    }
}

/// Whether a buffer format string describes items in this host's byte order.
///
/// PyO3 0.30 accepts a big-endian `float64` or `float32` format on a little-endian host and
/// would copy its bytes unswapped, so a buffer in the other byte order is not copied here; it
/// is read item by item like any other sequence, and gives the values PyO3's own conversion
/// gave.
fn native_byte_order(format: &std::ffi::CStr) -> bool {
    match format.to_bytes() {
        [_] | [b'@' | b'=', _] => true,
        [b'<', _] => cfg!(target_endian = "little"),
        [b'>' | b'!', _] => cfg!(target_endian = "big"),
        _ => false,
    }
}

/// Read the one long argument of a binding call, as [`Hold::samples`] does.
pub(crate) fn sample_argument<'py, T: Sample>(
    py: Python<'py>,
    data: &Bound<'py, PyAny>,
    name: &str,
) -> PyResult<Vec<T>> {
    Hold::new(py).samples(data, name)
}
