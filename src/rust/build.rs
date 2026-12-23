// build.rs
//
// Generates the raw FFI bindings from daoBase/include/dao.h via bindgen
// (see wrapper.h), and tells cargo where to find and link against libdao.

use std::env;
use std::path::PathBuf;

fn main() {
    println!("cargo:rerun-if-changed=wrapper.h");
    println!("cargo:rerun-if-changed=../../include/dao.h");
    println!("cargo:rerun-if-env-changed=DAOROOT");
    println!("cargo:rerun-if-env-changed=DAO_LIB_DIR");

    // Where libdao is, in order: $DAO_LIB_DIR (waf sets it to the libdao it
    // just built), an installed daoBase ($DAOROOT, `waf install`), the
    // in-tree waf build output (a checkout only `waf build`t), and the lib
    // folder next to this crate once installed ($DAOROOT/rust/dao).
    if let Ok(dir) = env::var("DAO_LIB_DIR") {
        println!("cargo:rustc-link-search=native={dir}");
    }
    if let Ok(daoroot) = env::var("DAOROOT") {
        println!("cargo:rustc-link-search=native={daoroot}/lib");
        println!("cargo:rustc-link-search=native={daoroot}/lib64");
    }
    let here = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    for rel in ["../../build/src", "../../lib", "../../lib64"] {
        let dir = here.join(rel);
        if dir.is_dir() {
            println!("cargo:rustc-link-search=native={}", dir.display());
        }
    }
    println!("cargo:rustc-link-lib=dylib=dao");

    let bindings = bindgen::Builder::default()
        .header("wrapper.h")
        // Layout-test assertions use `core::mem::offset_of!`, stable only
        // since Rust 1.77 - skip them so this builds on older toolchains
        // too (the struct layout is still generated correctly either way,
        // this only disables bindgen's own self-check of it).
        .layout_tests(false)
        .allowlist_type("IMAGE")
        .allowlist_type("IMAGE_METADATA")
        .allowlist_type("IMAGE_KEYWORD")
        .allowlist_type("DAO_SHM_INFO")
        .allowlist_function("daoShm.*")
        .allowlist_function("daoSem.*")
        .allowlist_function("daoSetLogLevel")
        .allowlist_function("daoGetLogLevel")
        .allowlist_var("_DATATYPE_.*")
        .allowlist_var("DAO_.*")
        .generate()
        .expect("Unable to generate bindings from dao.h - is libclang installed?");

    let out_path = PathBuf::from(env::var("OUT_DIR").unwrap());
    bindings
        .write_to_file(out_path.join("bindings.rs"))
        .expect("Couldn't write bindings!");
}
