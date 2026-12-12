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

thread_local! {
    static MODULES:RefCell<std::collections::BTreeMap<String,crate::module::Module>>=const{RefCell::new(std::collections::BTreeMap::new())};
}

/// Invoke by content digest. Only read and validate the supplied module on a
/// cache miss. The digest selects immutable code, never a caller-owned pointer.
/// # Safety
/// Caller provides immutable NUL-terminated strings. A null digest computes
/// the hash on every invocation. Release a non-null result once with transcend_free.
#[no_mangle]
pub unsafe extern "C" fn transcend_invoke_pinned(
    digest: *const c_char,
    module: *const c_char,
    request: *const c_char,
) -> *mut c_char {
    if module.is_null() || request.is_null() {
        return ptr::null_mut();
    }
    catch_unwind(|| {
        let data = unsafe { CStr::from_ptr(request) }.to_bytes();
        if data.len() > 512 << 10 {
            return None;
        }
        let bytes = || {
            let code = unsafe { CStr::from_ptr(module) }.to_bytes();
            (code.len() <= 2 << 20).then_some(code)
        };
        let computed;
        let id = if digest.is_null() {
            computed = format!("{:x}", Sha256::digest(bytes()?));
            computed.as_str()
        } else {
            let key = unsafe { CStr::from_ptr(digest) }.to_str().ok()?;
            if key.len() != 64 {
                return None;
            }
            key
        };
        MODULES.with(|cache| {
            let mut store = cache.borrow_mut();
            if !store.contains_key(id) {
                let code = bytes()?;
                if !digest.is_null() && format!("{:x}", Sha256::digest(code)) != id {
                    return None;
                }
                let loaded = crate::module::Module::load(code).ok()?;
                if store.len() >= 16 {
                    store.clear();
                }
                store.insert(id.to_owned(), loaded);
            }
            let answer = store.get(id)?.invoke(data).ok()?;
            let result = serde_json::to_vec(&answer).ok()?;
            if result.len() > 512 << 10 {
                return None;
            }
            Some(CString::new(result).ok()?.into_raw())
        })
    })
    .ok()
    .flatten()
    .unwrap_or(ptr::null_mut())
}

/// # Safety
/// Both pointers must reference valid immutable NUL-terminated strings during the call.
/// Free the result exactly once with transcend_free.
#[no_mangle]
pub unsafe extern "C" fn transcend_invoke(
    module: *const c_char,
    request: *const c_char,
) -> *mut c_char {
    unsafe { transcend_invoke_pinned(ptr::null(), module, request) }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn pinned_cache_rejects_unknown_code_and_supports_legacy_abi() {
        let m=CString::new(r#"{"schema":"transcend.module/1","procedures":{"x":{"public":true,"params":[],"body":[["return",["literal",7]]]}}}"#).unwrap();
        let q = CString::new(r#"{"entry":"x","args":{}}"#).unwrap();
        let key = CString::new(format!("{:x}", Sha256::digest(m.as_bytes()))).unwrap();
        let wrong = CString::new("0".repeat(64)).unwrap();
        unsafe {
            assert!(transcend_invoke_pinned(wrong.as_ptr(), m.as_ptr(), q.as_ptr()).is_null());
            for k in [key.as_ptr(), key.as_ptr(), ptr::null()] {
                let result = transcend_invoke_pinned(k, m.as_ptr(), q.as_ptr());
                assert!(!result.is_null());
                assert_eq!(
                    CStr::from_ptr(result).to_str().unwrap(),
                    r#"{"status":"returned","value":7}"#
                );
                transcend_free(result);
            }
        }
    }
}

thread_local! {
    static APPLICATION:RefCell<Option<(String,crate::module::application::Application)>>=const{RefCell::new(None)};
}

/// Dispatch an event or a group of procedure calls against a pinned application.
/// Only the decoded program is cached. State is supplied anew with every call.
/// # Safety
/// Caller provides immutable NUL-terminated strings until this call returns.
/// Use transcend_free exactly once for each non-null response.
#[no_mangle]
pub unsafe extern "C" fn transcend_dispatch_pinned(
    digest: *const c_char,
    program: *const c_char,
    request: *const c_char,
) -> *mut c_char {
    if digest.is_null() || program.is_null() || request.is_null() {
        return ptr::null_mut();
    }
    catch_unwind(|| {
        let id = unsafe { CStr::from_ptr(digest) }.to_str().ok()?;
        let data = unsafe { CStr::from_ptr(request) }.to_bytes();
        if id.len() != 64 || data.len() > 512 << 10 {
            return None;
        }
        APPLICATION.with(|cache| {
            let mut slot = cache.borrow_mut();
            if slot.as_ref().is_none_or(|(key, _)| key != id) {
                let bytes = unsafe { CStr::from_ptr(program) }.to_bytes();
                if bytes.len() > 64 << 20 || format!("{:x}", Sha256::digest(bytes)) != id {
                    return None;
                }
                *slot = Some((
                    id.into(),
                    crate::module::application::Application::load(bytes).ok()?,
                ));
            }
            let answer = slot.as_ref()?.1.dispatch(data).ok()?;
            let result = serde_json::to_vec(&answer).ok()?;
            if result.len() > 512 << 10 {
                return None;
            }
            Some(CString::new(result).ok()?.into_raw())
        })
    })
    .ok()
    .flatten()
    .unwrap_or(ptr::null_mut())
}
