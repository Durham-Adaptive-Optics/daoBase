// wrapper.h
//
// Feeds daoBase's public C API to bindgen (see build.rs). Points at
// ../../include/dao.h: the header of the repo (src/rust -> include), or the
// installed one once `waf install` has copied this crate to
// $DAOROOT/rust/dao (-> $DAOROOT/include).
#include "../../include/dao.h"
