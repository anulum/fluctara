// SPDX-License-Identifier: AGPL-3.0-or-later
// Commercial license available
// © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
// © Code 2020–2026 Miroslav Šotek. All rights reserved.
// ORCID: 0009-0009-3560-0851
// Contact: www.anulum.li | protoscience@anulum.li
// Fluctara — Generic RFC 8259 JSON cursor over UTF-8 byte slices

//! Generic RFC 8259 JSON cursor with bounded nesting and exact `f64` parsing.

use crate::exact_float::parse_f64_exact;

const MAX_SKIP_DEPTH: usize = 64;

pub(crate) struct JsonCursor<'a> {
    bytes: &'a [u8],
    pos: usize,
}

impl<'a> JsonCursor<'a> {
    pub(crate) const fn new(input: &'a str) -> Self {
        Self {
            bytes: input.as_bytes(),
            pos: 0,
        }
    }

    #[inline]
    pub(crate) fn skip_ws(&mut self) {
        while let Some(&b) = self.bytes.get(self.pos) {
            if matches!(b, b' ' | b'\t' | b'\n' | b'\r') {
                self.pos += 1;
            } else {
                break;
            }
        }
    }

    #[inline]
    pub(crate) fn peek(&mut self) -> Option<u8> {
        self.skip_ws();
        self.bytes.get(self.pos).copied()
    }

    #[inline(never)]
    pub(crate) fn expect_byte(&mut self, expected: u8) -> Result<(), ()> {
        self.skip_ws();
        if self.bytes.get(self.pos).copied() == Some(expected) {
            self.pos += 1;
            Ok(())
        } else {
            Err(())
        }
    }

    #[inline]
    pub(crate) const fn is_eof(&self) -> bool {
        self.pos == self.bytes.len()
    }

    #[inline(never)]
    pub(crate) fn consume_literal(&mut self, lit: &[u8]) -> Result<(), ()> {
        self.skip_ws();
        if self.bytes[self.pos..].starts_with(lit) {
            self.pos += lit.len();
            Ok(())
        } else {
            Err(())
        }
    }

    #[inline(never)]
    pub(crate) fn parse_bool(&mut self) -> Result<bool, ()> {
        match self.peek() {
            Some(b't') => {
                self.consume_literal(b"true")?;
                Ok(true)
            }
            Some(b'f') => {
                self.consume_literal(b"false")?;
                Ok(false)
            }
            _ => Err(()),
        }
    }

    fn parse_hex4(&mut self) -> Result<u16, ()> {
        let mut val = 0_u16;
        for _ in 0..4 {
            let b = *self.bytes.get(self.pos).ok_or(())?;
            self.pos += 1;
            let digit = match b {
                b'0'..=b'9' => (b - b'0') as u16,
                b'a'..=b'f' => (b - b'a' + 10) as u16,
                b'A'..=b'F' => (b - b'A' + 10) as u16,
                _ => return Err(()),
            };
            val = (val << 4) | digit;
        }
        Ok(val)
    }

    #[inline(never)]
    pub(crate) fn parse_string(&mut self) -> Result<String, ()> {
        self.expect_byte(b'"')?;
        let mut out = String::new();
        let mut chunk_start = self.pos;
        while let Some(&b) = self.bytes.get(self.pos) {
            if b == b'"' {
                let tail =
                    core::str::from_utf8(&self.bytes[chunk_start..self.pos]).map_err(|_| ())?;
                out.push_str(tail);
                self.pos += 1;
                return Ok(out);
            }
            if b < 0x20 {
                return Err(());
            }
            if b == b'\\' {
                let seg =
                    core::str::from_utf8(&self.bytes[chunk_start..self.pos]).map_err(|_| ())?;
                out.push_str(seg);
                self.pos += 1;
                let esc = *self.bytes.get(self.pos).ok_or(())?;
                self.pos += 1;
                match esc {
                    b'"' => out.push('"'),
                    b'\\' => out.push('\\'),
                    b'/' => out.push('/'),
                    b'b' => out.push('\u{0008}'),
                    b'f' => out.push('\u{000C}'),
                    b'n' => out.push('\n'),
                    b'r' => out.push('\r'),
                    b't' => out.push('\t'),
                    b'u' => {
                        let code = self.parse_hex4()?;
                        if (0xD800..=0xDBFF).contains(&code) {
                            if self.bytes.get(self.pos..self.pos + 2) != Some(b"\\u") {
                                return Err(());
                            }
                            self.pos += 2;
                            let low = self.parse_hex4()?;
                            if !(0xDC00..=0xDFFF).contains(&low) {
                                return Err(());
                            }
                            let combined = 0x10000
                                + (((u32::from(code) - 0xD800) << 10) | (u32::from(low) - 0xDC00));
                            let ch = char::from_u32(combined).ok_or(())?;
                            out.push(ch);
                        } else if (0xDC00..=0xDFFF).contains(&code) {
                            return Err(());
                        } else {
                            let ch = char::from_u32(u32::from(code)).ok_or(())?;
                            out.push(ch);
                        }
                    }
                    _ => return Err(()),
                }
                chunk_start = self.pos;
            } else {
                self.pos += 1;
            }
        }
        Err(())
    }

    #[inline(never)]
    fn scan_number_slice(&mut self) -> Result<&'a str, ()> {
        self.skip_ws();
        let start = self.pos;
        if self.bytes.get(self.pos) == Some(&b'-') {
            self.pos += 1;
        }
        match self.bytes.get(self.pos).copied() {
            Some(b'0') => {
                self.pos += 1;
            }
            Some(b'1'..=b'9') => {
                self.pos += 1;
                while matches!(self.bytes.get(self.pos), Some(b'0'..=b'9')) {
                    self.pos += 1;
                }
            }
            _ => return Err(()),
        }
        if self.bytes.get(self.pos) == Some(&b'.') {
            self.pos += 1;
            let frac_start = self.pos;
            while matches!(self.bytes.get(self.pos), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
            if self.pos == frac_start {
                return Err(());
            }
        }
        if matches!(self.bytes.get(self.pos), Some(b'e' | b'E')) {
            self.pos += 1;
            if matches!(self.bytes.get(self.pos), Some(b'+' | b'-')) {
                self.pos += 1;
            }
            let exp_start = self.pos;
            while matches!(self.bytes.get(self.pos), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
            if self.pos == exp_start {
                return Err(());
            }
        }
        core::str::from_utf8(&self.bytes[start..self.pos]).map_err(|_| ())
    }

    #[inline(never)]
    pub(crate) fn parse_u64(&mut self) -> Result<u64, ()> {
        let s = self.scan_number_slice()?;
        let mut val = 0_u64;
        for &b in s.as_bytes() {
            if !b.is_ascii_digit() {
                return Err(());
            }
            val = val
                .checked_mul(10)
                .and_then(|v| v.checked_add(u64::from(b - b'0')))
                .ok_or(())?;
        }
        Ok(val)
    }

    #[inline(never)]
    pub(crate) fn parse_usize(&mut self) -> Result<usize, ()> {
        let v = self.parse_u64()?;
        usize::try_from(v).map_err(|_| ())
    }

    #[inline(never)]
    pub(crate) fn parse_f64(&mut self) -> Result<f64, ()> {
        let s = self.scan_number_slice()?;
        parse_f64_exact(s)
    }

    #[inline(never)]
    pub(crate) fn parse_opt_string(&mut self) -> Result<Option<String>, ()> {
        if self.peek() == Some(b'n') {
            self.consume_literal(b"null")?;
            Ok(None)
        } else {
            Ok(Some(self.parse_string()?))
        }
    }

    #[inline(never)]
    pub(crate) fn next_array_item(&mut self, first: &mut bool) -> Result<bool, ()> {
        if *first {
            self.expect_byte(b'[')?;
            *first = false;
            if self.peek() == Some(b']') {
                self.pos += 1;
                return Ok(false);
            }
            Ok(true)
        } else {
            match self.peek() {
                Some(b',') => {
                    self.pos += 1;
                    Ok(true)
                }
                Some(b']') => {
                    self.pos += 1;
                    Ok(false)
                }
                _ => Err(()),
            }
        }
    }

    #[inline(never)]
    pub(crate) fn next_object_key(&mut self, first: &mut bool) -> Result<Option<String>, ()> {
        if *first {
            self.expect_byte(b'{')?;
            *first = false;
            if self.peek() == Some(b'}') {
                self.pos += 1;
                return Ok(None);
            }
        } else {
            match self.peek() {
                Some(b',') => self.pos += 1,
                Some(b'}') => {
                    self.pos += 1;
                    return Ok(None);
                }
                _ => return Err(()),
            }
        }
        let key = self.parse_string()?;
        self.expect_byte(b':')?;
        Ok(Some(key))
    }

    #[inline(never)]
    pub(crate) fn parse_f64_vec(&mut self) -> Result<Vec<f64>, ()> {
        let mut out = Vec::new();
        let mut first = true;
        while self.next_array_item(&mut first)? {
            out.push(self.parse_f64()?);
        }
        Ok(out)
    }

    #[inline(never)]
    pub(crate) fn parse_usize_vec(&mut self) -> Result<Vec<usize>, ()> {
        let mut out = Vec::new();
        let mut first = true;
        while self.next_array_item(&mut first)? {
            out.push(self.parse_usize()?);
        }
        Ok(out)
    }

    #[inline(never)]
    pub(crate) fn parse_string_vec(&mut self) -> Result<Vec<String>, ()> {
        let mut out = Vec::new();
        let mut first = true;
        while self.next_array_item(&mut first)? {
            out.push(self.parse_string()?);
        }
        Ok(out)
    }

    #[inline(never)]
    pub(crate) fn skip_value(&mut self, depth: usize) -> Result<(), ()> {
        if depth > MAX_SKIP_DEPTH {
            return Err(());
        }
        match self.peek() {
            Some(b'"') => {
                let _ = self.parse_string()?;
                Ok(())
            }
            Some(b't') => self.consume_literal(b"true"),
            Some(b'f') => self.consume_literal(b"false"),
            Some(b'n') => self.consume_literal(b"null"),
            Some(b'-' | b'0'..=b'9') => {
                let _ = self.scan_number_slice()?;
                Ok(())
            }
            Some(b'[') => {
                let mut first = true;
                while self.next_array_item(&mut first)? {
                    self.skip_value(depth + 1)?;
                }
                Ok(())
            }
            Some(b'{') => {
                let mut first = true;
                while self.next_object_key(&mut first)?.is_some() {
                    self.skip_value(depth + 1)?;
                }
                Ok(())
            }
            _ => Err(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cursor_parses_strings_surrogates_primitives_and_arrays() {
        let mut cur = JsonCursor::new(r#"  "hello\n\"\u00e9\uD83C\uDFB5"  "#);
        assert_eq!(
            cur.parse_string().expect("str"),
            "hello\n\"\u{00e9}\u{1f3b5}"
        );
        cur.skip_ws();
        assert!(cur.peek().is_none());

        let mut opt_null = JsonCursor::new("null");
        assert_eq!(opt_null.parse_opt_string().expect("null"), None);

        let mut opt_str = JsonCursor::new(r#""ok""#);
        assert_eq!(opt_str.parse_opt_string().expect("str"), Some("ok".into()));

        let mut b = JsonCursor::new("true");
        assert!(b.parse_bool().expect("true"));
        let mut bf = JsonCursor::new("false");
        assert!(!bf.parse_bool().expect("false"));

        let mut nums = JsonCursor::new("[1.5, -2.25, 0]");
        assert_eq!(
            nums.parse_f64_vec().expect("f64 vec"),
            vec![1.5, -2.25, 0.0]
        );

        let mut ids = JsonCursor::new("[0, 1, 42]");
        assert_eq!(ids.parse_usize_vec().expect("usize vec"), vec![0, 1, 42]);

        let mut names = JsonCursor::new(r#"["a", "b"]"#);
        assert_eq!(
            names.parse_string_vec().expect("string vec"),
            vec!["a".to_string(), "b".to_string()]
        );
    }

    #[test]
    fn cursor_enforces_skip_depth_and_rejects_malformed_tokens() {
        let ok_nested = format!(
            "{}0{}",
            "[".repeat(MAX_SKIP_DEPTH),
            "]".repeat(MAX_SKIP_DEPTH)
        );
        let mut cur_ok = JsonCursor::new(&ok_nested);
        assert!(cur_ok.skip_value(0).is_ok());

        let too_deep = format!(
            "{}0{}",
            "[".repeat(MAX_SKIP_DEPTH + 1),
            "]".repeat(MAX_SKIP_DEPTH + 1)
        );
        let mut cur_deep = JsonCursor::new(&too_deep);
        assert!(cur_deep.skip_value(0).is_err());

        for bad_str in [
            r#""\uD800""#,
            r#""\uDC00""#,
            r#""\uD800\u0041""#,
            r#""\x41""#,
            "\"raw\nctrl\"",
        ] {
            let mut cur = JsonCursor::new(bad_str);
            assert!(
                cur.parse_string().is_err(),
                "expected string rejection: {bad_str:?}"
            );
        }

        for bad_num in ["01", "-01", ".5", "1.", "1e", "1e+", "NaN"] {
            let mut cur = JsonCursor::new(bad_num);
            let parsed_all = cur.parse_f64().is_ok() && {
                cur.skip_ws();
                cur.is_eof()
            };
            assert!(!parsed_all, "expected number rejection: {bad_num:?}");
        }
    }
}
