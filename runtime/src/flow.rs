//! Host effects never cross the ABI. A cursor accepts exactly one reply per
//! dispatched block. Nested callbacks have independent cursors and no Rust
//! borrow survives the return to the host.
use serde::Deserialize;
use std::{
    cell::RefCell,
    collections::HashMap,
    ffi::{c_char, CStr},
    panic::catch_unwind,
    rc::Rc,
};

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "lowercase", deny_unknown_fields)]
enum Block {
    Run { next: usize },
    Branch { next: usize, otherwise: usize },
    Exit,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Graph {
    entry: usize,
    blocks: Vec<Block>,
}
impl Graph {
    fn parse(raw: &[u8]) -> Option<Self> {
        let g: Graph = serde_json::from_slice(raw).ok()?;
        let n = g.blocks.len();
        if g.entry == 0 || g.entry > n || n > 4096 {
            return None;
        }
        for b in &g.blocks {
            match b {
                Block::Run { next } if *next > n => return None,
                Block::Branch { next, otherwise } if *next > n || *otherwise > n => return None,
                _ => {}
            }
        }
        Some(g)
    }
}
struct Cursor {
    graph: Rc<Graph>,
    pc: usize,
    remaining: u32,
}
impl Cursor {
    fn advance(&mut self, reply: i32) -> Option<i32> {
        self.remaining = self.remaining.checked_sub(1)?;
        let pc = if self.pc == 0 && reply == 0 {
            self.graph.entry
        } else {
            match (self.graph.blocks.get(self.pc.checked_sub(1)?)?, reply) {
                (Block::Run { next }, 0) | (Block::Branch { next, .. }, 1) => *next,
                (Block::Branch { otherwise, .. }, 2) => *otherwise,
                _ => return None,
            }
        };
        self.pc = pc;
        Some(pc as i32)
    }
}

#[derive(Default)]
struct Store {
    cache: HashMap<Vec<u8>, Rc<Graph>>,
    bytes: usize,
    frames: HashMap<i64, Cursor>,
    last: i64,
}
impl Store {
    fn begin(&mut self, raw: &[u8]) -> Option<i64> {
        if raw.len() > 256 << 10 || self.frames.len() >= 256 {
            return None;
        }
        let graph = if let Some(g) = self.cache.get(raw) {
            g.clone()
        } else {
            let g = Rc::new(Graph::parse(raw)?);
            if self.bytes + raw.len() > 8 << 20 || self.cache.len() >= 4096 {
                self.cache.clear();
                self.bytes = 0;
            }
            self.bytes += raw.len();
            self.cache.insert(raw.to_vec(), g.clone());
            g
        };
        self.last = self.last.checked_add(1)?;
        self.frames.insert(
            self.last,
            Cursor {
                graph,
                pc: 0,
                remaining: 1_000_000,
            },
        );
        Some(self.last)
    }
    fn step(&mut self, id: i64, reply: i32) -> i32 {
        let pc = self
            .frames
            .get_mut(&id)
            .and_then(|c| c.advance(reply))
            .unwrap_or(-1);
        if pc <= 0 {
            self.frames.remove(&id);
        }
        pc
    }
}
thread_local! {
    static STORE: RefCell<Store> = RefCell::default();
}

/// # Safety
/// Caller provides immutable NUL terminated JSON for this call. Zero means
/// that no block has run and the host may use its original implementation.
#[no_mangle]
pub unsafe extern "C" fn transcend_flow_begin(graph: *const c_char) -> i64 {
    if graph.is_null() {
        return 0;
    }
    catch_unwind(|| {
        let raw = unsafe { CStr::from_ptr(graph) }.to_bytes();
        STORE.with(|s| s.borrow_mut().begin(raw))
    })
    .ok()
    .flatten()
    .unwrap_or(0)
}

/// Reply 0 starts the program or acknowledges an action, 1/2 mean true/false.
/// A negative address is a terminal error and must never trigger replay.
#[no_mangle]
pub extern "C" fn transcend_flow_step(id: i64, reply: i32) -> i32 {
    catch_unwind(|| STORE.with(|s| s.borrow_mut().step(id, reply))).unwrap_or(-1)
}

#[no_mangle]
pub extern "C" fn transcend_flow_close(id: i64) {
    let _ = catch_unwind(|| STORE.with(|s| s.borrow_mut().frames.remove(&id)));
}

#[cfg(test)]
mod tests {
    use super::*;
    const GRAPH: &[u8] =
        br#"{"entry":2,"blocks":[{"op":"run","next":2},{"op":"branch","next":1,"otherwise":0}]}"#;
    #[test]
    fn interleaved_calls_and_exit_are_isolated() {
        let mut s = Store::default();
        let a = s.begin(GRAPH).unwrap();
        let b = s.begin(GRAPH).unwrap();
        assert_eq!(s.cache.len(), 1);
        assert_eq!(s.step(a, 0), 2);
        assert_eq!(s.step(b, 0), 2);
        assert_eq!(s.step(a, 1), 1);
        assert_eq!(s.step(b, 2), 0);
        assert_eq!(s.step(b, 0), -1);
        assert_eq!(s.step(a, 0), 2);
        assert_eq!(s.step(a, 2), 0);
        assert!(s.frames.is_empty());
    }
    #[test]
    fn invalid_targets_replies_and_exhaustion_are_terminal() {
        let mut s = Store::default();
        assert!(s
            .begin(br#"{"entry":1,"blocks":[{"op":"run","next":2}]}"#)
            .is_none());
        let a = s.begin(GRAPH).unwrap();
        assert_eq!(s.step(a, 0), 2);
        assert_eq!(s.step(a, 0), -1);
        assert_eq!(s.step(a, 1), -1);
        let b = s.begin(GRAPH).unwrap();
        s.frames.get_mut(&b).unwrap().remaining = 1;
        assert_eq!(s.step(b, 0), 2);
        assert_eq!(s.step(b, 1), -1);
        assert!(s.frames.is_empty());
    }
}
