//! A reader follows a SHM removed and made again (a pipeline restart).
use dao::Shm;
use std::thread::sleep;
use std::time::Duration;

const P: &str = "/tmp/rsReattachTest.im.shm";

fn wipe() {
    let _ = std::fs::remove_file(P);
    if let Ok(rd) = std::fs::read_dir("/dev/shm") {
        for e in rd.flatten() {
            if e.file_name().to_string_lossy().starts_with("sem.rsReattachTest_") {
                let _ = std::fs::remove_file(e.path());
            }
        }
    }
}

#[test]
fn follows_a_restart() {
    wipe();
    {
        let mut w = Shm::create::<f32>(P, &[4, 4]).unwrap();
        w.set_data(&[1.0f32; 16]).unwrap();
        std::mem::forget(w); // keep the file, as a writer process that exits
    }
    let mut d0 = Shm::open(P).unwrap(); // off by default: stays on the SHM it opened
    let mut r = Shm::open(P).unwrap();
    r.set_auto_reattach(true);
    assert_eq!(r.get_data::<f32>().unwrap()[0], 1.0);
    assert!(!r.is_stale());

    wipe();
    assert!(!r.is_stale(), "absent: not stale");
    assert_eq!(r.get_data::<f32>().unwrap()[0], 1.0, "old mapping kept meanwhile");

    let mut w = Shm::create::<f32>(P, &[2, 3]).unwrap();
    w.set_data(&[7.0f32; 6]).unwrap();
    assert!(r.is_stale());
    sleep(Duration::from_millis(1100)); // the check runs at most once per second
    let d = r.get_data::<f32>().unwrap();
    assert_eq!((d.len(), d[0]), (6, 7.0));
    assert_eq!(r.generation(), 1);
    assert_eq!(r.shape()[..2], [2, 3]);
    assert_eq!(d0.get_data::<f32>().unwrap()[0], 1.0, "default: stays on the old SHM");
    assert_eq!(d0.generation(), 0);

    // set_data from a reader handle lands in the new SHM
    let mut w2 = Shm::open(P).unwrap();
    w2.set_auto_reattach(true);
    sleep(Duration::from_millis(1100)); // w2's first check is now: its file is current anyway
    w2.set_data(&[9.0f32; 6]).unwrap();
    assert_eq!(w.get_data::<f32>().unwrap()[0], 9.0);

    // explicit API, and opting out
    let mut off = Shm::open(P).unwrap();
    off.set_auto_reattach(false);
    drop(w);
    wipe();
    let mut w = Shm::create::<f32>(P, &[1, 2]).unwrap();
    w.set_data(&[5.0f32; 2]).unwrap();
    sleep(Duration::from_millis(1100));
    assert_eq!(off.get_data::<f32>().unwrap().len(), 6, "opted out: still the old one");
    assert_eq!(off.reattach(false), Ok(true));
    assert_eq!(off.get_data::<f32>().unwrap(), &[5.0f32, 5.0]);
    wipe();
}
