//! Optional local PHP binding. One plan cache per calling thread, no guest pointers.
use crate::{Program, Request};
use sha2::{Digest, Sha256};
use std::{
    cell::RefCell,
    ffi::{c_char, CStr, CString},
    panic::catch_unwind,
    ptr,
};
thread_local! {
    static CACHE:RefCell<Option<Program>>=const{RefCell::new(None)};
}

/// # Safety
/// Caller provides two valid, immutable, NUL-terminated strings until this
/// call returns. Returned string must be released once via transcend_free.
#[no_mangle]
pub unsafe extern "C" fn transcend_eval(
    plan: *const c_char,
    request: *const c_char,
) -> *mut c_char {
    if plan.is_null() || request.is_null() {
        return ptr::null_mut();
    }
    catch_unwind(|| {
        let bytes = unsafe { CStr::from_ptr(plan) }.to_bytes();
        let data = unsafe { CStr::from_ptr(request) }.to_bytes();
        if bytes.len() > 2 << 20 || data.len() > 512 << 10 {
            return None;
        }
        let input: Request = serde_json::from_slice(data).ok()?;
        let digest = format!("{:x}", Sha256::digest(bytes));
        CACHE.with(|cache| {
            let mut slot = cache.borrow_mut();
            if slot.as_ref().map(|p| &p.digest) != Some(&digest) {
                *slot = Some(Program::load(bytes).ok()?);
            }
            let answer = slot.as_ref()?.run(&input).ok()?;
            let data = serde_json::to_vec(&answer).ok()?;
            if data.len() >= (512 << 10) {
                return None;
            }
            Some(CString::new(data).ok()?.into_raw())
        })
    })
    .ok()
    .flatten()
    .unwrap_or(ptr::null_mut())
}

/// # Safety
/// Pointer must be null or a live result of transcend_eval, passed exactly once.
#[no_mangle]
pub unsafe extern "C" fn transcend_free(response: *mut c_char) {
    if !response.is_null() {
        drop(unsafe { CString::from_raw(response) })
    }
}
