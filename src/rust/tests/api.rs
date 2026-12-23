//! The client's reads, metadata, waits, FIFO and semaphores (as daoShm.py).
use dao::{info, ComplexF32, DataType, Part, Shm, ERR_TYPE, PART_MAX};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

fn wipe(path: &str) {
    let _ = std::fs::remove_file(path);
    let stem = std::path::Path::new(path).file_name().unwrap().to_string_lossy().replace(".im.shm", "");
    if let Ok(rd) = std::fs::read_dir("/dev/shm") {
        for e in rd.flatten() {
            if e.file_name().to_string_lossy().starts_with(&format!("sem.{}_", stem)) {
                let _ = std::fs::remove_file(e.path());
            }
        }
    }
}

#[test]
fn type_metadata_and_reads() {
    let p = "/tmp/rsApiTest.im.shm";
    wipe(p);
    let mut w = Shm::create::<f32>(p, &[3, 2]).unwrap();
    let frame: Vec<f32> = (0..6).map(|v| v as f32).collect();
    w.set_data(&frame).unwrap();

    let mut r = Shm::open(p).unwrap();
    assert_eq!(r.atype(), Some(DataType::Float));
    assert_eq!(r.naxis(), 2);
    assert_eq!(r.nelement(), 6);
    assert_eq!(r.get_data::<f32>().unwrap(), &frame[..]);
    assert_eq!(r.get_data::<u16>().err(), Some(ERR_TYPE)); // not its type
    assert_eq!(r.get_bytes().unwrap().len(), 24);
    let m0 = r.metadata(None);
    assert_eq!((m0.gpu_device, m0.gpu_size, m0.gpu_flags), (0, 0, 0));
    assert!(m0.layout >= 2);

    // raw bytes, in the SHM's own type
    let bytes: Vec<u8> = [9.0f32; 6].iter().flat_map(|v| v.to_le_bytes()).collect();
    r.set_bytes(&bytes).unwrap();
    assert_eq!(r.get_data::<f32>().unwrap(), &[9.0f32; 6]);
    assert_eq!(r.set_bytes(&bytes[..8]).err(), Some(ERR_TYPE)); // not one frame
    w.set_data(&frame).unwrap();
    assert!(!r.is_gpu());

    let m = r.metadata(None);
    assert_eq!(m.size, [3, 2, 0]);
    assert_eq!(m.atype, DataType::Float as u8);
    assert_eq!(m.cnt0, 3);
    assert!(!m.write);
    // stamped by the write, now
    let age = SystemTime::now().duration_since(r.timestamp()).unwrap_or_default();
    assert!(age < Duration::from_secs(60), "timestamp {:?} old", age);
    assert_eq!(r.timestamp(), UNIX_EPOCH + Duration::from_nanos(m.atime_ns as u64));
    drop(w);
    drop(r);
    wipe(p);
}

#[test]
fn complex_elements() {
    let p = "/tmp/rsApiComplex.im.shm";
    wipe(p);
    let mut w = Shm::create::<ComplexF32>(p, &[2]).unwrap();
    let z = [ComplexF32 { re: 1.0, im: -1.0 }, ComplexF32 { re: 2.0, im: 0.5 }];
    w.set_data(&z).unwrap();
    let mut r = Shm::open(p).unwrap();
    assert_eq!(r.atype(), Some(DataType::ComplexFloat));
    assert_eq!(r.get_data::<ComplexF32>().unwrap(), &z[..]);
    drop(w);
    drop(r);
    wipe(p);
}

#[test]
fn waits_and_semaphore_users() {
    let p = "/tmp/rsApiWait.im.shm";
    wipe(p);
    let w = Shm::create::<f32>(p, &[4]).unwrap();
    let mut r = Shm::open(p).unwrap();
    assert_eq!(r.wait_timeout(Duration::from_millis(50)), Ok(false)); // nothing written
    let s = r.sem();
    assert!(s >= 0);
    assert_eq!(r.sem_in_use(s), Ok(true));
    let users = r.sem_users();
    assert!(users.contains_key(&s));
    #[cfg(target_os = "linux")]
    assert_eq!(users[&s], vec![std::process::id() as i32]);

    let t = std::thread::spawn(move || {
        // a writer of its own in this thread (a Shm stays in its thread)
        let mut w2 = Shm::open(p).unwrap();
        std::thread::sleep(Duration::from_millis(50));
        w2.set_data(&[7.0f32; 4]).unwrap();
    });
    assert_eq!(r.wait_timeout(Duration::from_secs(5)), Ok(true));
    assert_eq!(r.get_data::<f32>().unwrap()[0], 7.0);
    t.join().unwrap();
    r.release_sem().unwrap();
    assert_eq!(r.sem_in_use(s), Ok(false));
    drop(w);
    drop(r);
    wipe(p);
}

#[test]
fn fifo_history() {
    let p = "/tmp/rsApiFifo.im.shm";
    wipe(p);
    let mut w = Shm::create_fifo::<i32>(p, &[2], 4).unwrap();
    let mut r = Shm::open(p).unwrap();
    assert_eq!(r.fifo_size(), 4);
    r.reset_tail().unwrap();
    for k in 1..=5 {
        w.set_data(&[k, -k]).unwrap();
    }
    let h = r.get_history::<i32>(3).unwrap();
    assert_eq!(h, vec![vec![3, -3], vec![4, -4], vec![5, -5]]);
    assert!(r.get_history::<i32>(5).is_err()); // deeper than the FIFO
    let last = r.metadata(None).fifo_last_written;
    assert_eq!(r.get_data_at::<i32>(last).unwrap(), &[5, -5]);
    drop(w);
    drop(r);
    wipe(p);
}

#[test]
fn create_with_a_runtime_type() {
    let p = "/tmp/rsApiRuntime.im.shm";
    wipe(p);
    let w = Shm::create_with_type(p, &[5], DataType::UInt16).unwrap();
    assert_eq!(w.atype(), Some(DataType::UInt16));
    assert_eq!(w.nelement(), 5);
    drop(w);
    wipe(p);
}

#[test]
fn info_without_opening() {
    let p = "/tmp/rsApiInfo.im.shm";
    wipe(p);
    assert!(info(p).is_err()); // absent
    let mut w = Shm::create_fifo::<u16>(p, &[4, 2], 3).unwrap();
    w.set_data(&[1u16; 8]).unwrap();
    w.set_data(&[2u16; 8]).unwrap();
    let i = info(p).unwrap();
    assert_eq!(i.shape(), vec![4, 2]);
    assert_eq!(i.dtype(), Some(DataType::UInt16));
    assert_eq!((i.nelement, i.fifo_size), (8, 3));
    assert_eq!(i.cnt0, 2); // of the newest frame
    assert_eq!(i.fifo_last_written, 1); // the first write fills slot 0
    assert!(!i.gpu && !i.write && i.atime_ns > 0);
    std::fs::write("/tmp/rsApiNotShm.im.shm", b"hello").unwrap();
    assert!(info("/tmp/rsApiNotShm.im.shm").is_err());
    let _ = std::fs::remove_file("/tmp/rsApiNotShm.im.shm");
    drop(w);
    wipe(p);
}

#[test]
fn partial_writes_and_reads() {
    let p = "/tmp/rsApiPart.im.shm";
    wipe(p);
    let (rows, cols, lines) = (32u32, 16u32, 4u32);
    let npkt = (rows / lines) as u16;
    let mut w = Shm::create::<u16>(p, &[cols, rows]).unwrap();
    let mut r = Shm::open(p).unwrap();

    assert_eq!(r.check_part::<u16>(1, 1).unwrap(), Part::NotReady);
    assert_eq!(r.check_part::<f32>(1, 1).err(), Some(ERR_TYPE));
    w.set_data_part(&vec![5u16; cols as usize], 0, 1, npkt, 1).unwrap();
    match r.check_part::<u16>(1, 1).unwrap() {
        Part::Ready(f) => assert_eq!((f.len(), f[0]), ((rows * cols) as usize, 5)),
        other => panic!("{:?}", other),
    }
    // past PART_MAX: written, not waitable
    assert!(w.set_data_part(&vec![5u16; cols as usize], 0, PART_MAX, npkt, 1).is_ok());
    assert!(r.wait_part::<u16>(1, PART_MAX, None, 0).is_err());
    assert!(w.set_data_part(&vec![0u16; cols as usize], rows * cols - 1, 2, npkt, 1).is_err());
    w.set_data_part_finalize().unwrap();
    w.set_data_part(&vec![6u16; cols as usize], 0, 1, npkt, 2).unwrap();
    assert_eq!(r.wait_part::<u16>(1, 1, None, 0).unwrap(), Part::Overwritten);
    assert_eq!(r.wait_part::<u16>(3, 2, Some(Duration::from_millis(20)), 0).unwrap(), Part::Timeout);

    // a writer thread, line by line; the reader waits for each packet
    let writer = std::thread::spawn(move || {
        let mut w = Shm::open(p).unwrap();
        std::thread::sleep(Duration::from_millis(50));
        for f in 10..20u64 {
            for k in 1..=npkt {
                for l in 0..lines {
                    let row = (k as u32 - 1) * lines + l;
                    let line = vec![(f * 100) as u16 + row as u16; cols as usize];
                    w.set_data_part(&line, row * cols, k, npkt, f).unwrap();
                }
                std::thread::sleep(Duration::from_micros(300));
            }
            w.set_data_part_finalize().unwrap();
        }
    });
    assert_eq!(r.wait_part::<u16>(3, 2, Some(Duration::from_millis(20)), -1).unwrap(), Part::Timeout);
    for f in 10..20u64 {
        // sleep only, spin only, spin then sleep
        let spin = [0i64, -1, 50_000][(f % 3) as usize];
        for k in 1..=npkt {
            let row = (k as u32 - 1) * lines;
            match r.wait_part::<u16>(f, k, Some(Duration::from_secs(5)), spin).unwrap() {
                Part::Ready(frame) => assert_eq!(frame[(row * cols) as usize], (f * 100) as u16 + row as u16),
                other => panic!("frame {} packet {}: {:?}", f, k, other),
            }
        }
    }
    writer.join().unwrap();
    drop(w);
    drop(r);
    wipe(p);
}

#[test]
fn packet_table() {
    let p = "/tmp/rsApiTbl.im.shm";
    wipe(p);
    let (rows, cols, lines) = (32u32, 16u32, 4u32);
    let npkt = rows / lines;
    let mut w = Shm::create::<u16>(p, &[cols, rows]).unwrap();
    let mut r = Shm::open(p).unwrap();

    assert_eq!(r.part_range(1).unwrap(), None);
    assert!(r.wait_part_range::<u16>(1, 1, None, 0).unwrap().is_none());

    w.set_part_layout_uniform(npkt, 1).unwrap();
    assert_eq!(r.part_range(0).unwrap(), Some(0..0));
    let per = (lines * cols) as usize;
    assert_eq!(r.part_range(2).unwrap(), Some(per..2 * per));
    assert_eq!(info(p).unwrap().part_count, npkt + 1);

    // packet 2 written line by line: announced by its last line
    let line = vec![7u16; cols as usize];
    for l in 0..lines {
        assert_eq!(r.check_part::<u16>(3, 2).unwrap(), Part::NotReady);
        w.set_data_part(&line, (lines + l) * cols, 2, npkt as u16, 3).unwrap();
    }
    match r.wait_part_range::<u16>(3, 2, Some(Duration::from_secs(1)), 0).unwrap() {
        Some((Part::Ready(frame), range)) => {
            assert_eq!(range, per..2 * per);
            assert!(frame[range].iter().all(|&v| v == 7));
        }
        other => panic!("{:?}", other.map(|(_, r)| r)),
    }

    // in place
    w.write_frame::<u16>().unwrap()[per * 3] = 42;
    w.announce_part(4, 3).unwrap();
    match r.check_part::<u16>(3, 4).unwrap() {
        Part::Ready(frame) => assert_eq!(frame[per * 3], 42),
        other => panic!("{:?}", other),
    }

    w.set_part_layout(&[0, 10, 10, 300]).unwrap();
    assert_eq!(r.part_range(2).unwrap(), Some(10..300));
    assert!(w.set_part_layout(&[0, 20, 10]).is_err());
    w.set_part_layout(&[]).unwrap();
    assert_eq!(r.part_range(1).unwrap(), None);
    drop(w);
    drop(r);
    wipe(p);
}
