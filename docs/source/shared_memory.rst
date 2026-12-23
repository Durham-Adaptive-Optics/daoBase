Shared Memory 
=============

DAO is based on independent processes interacting via shared memory.

.. image:: _static/SHM.png
   :width: 300px
   :alt: Shared Memory Structure.

This shared memory provides a low latency, high performance data interface and synchronization mechanism.

Overview
--------

The Durham AO (DAO) system uses a shared memory architecture for efficient data exchange between processes. The shared memory interface is designed to:

* Allow low-latency data transfer between processes
* Support multiple platforms (Linux, macOS, Windows)
* Provide synchronization mechanisms via semaphores
* Handle various data types for scientific computing

Core Components
---------------

The shared memory system consists of several key components:

1. **IMAGE structure**: The main container that holds metadata and points to the shared data array
2. **IMAGE_METADATA**: Contains information about the image dimensions, data type, timestamps, and counters
3. **Semaphores**: Used for inter-process synchronization when data is updated
4. **Cross-platform layer**: Abstracts system-specific implementations (POSIX vs Windows)

Supported Data Types
--------------------

The system supports the following data types:

* Integer types (8, 16, 32 and 64-bit, signed and unsigned)
* Floating point types (single and double precision)
* Complex numbers (single and double precision)

Creating Shared Memory
----------------------

To create a shared memory segment:

.. code-block:: python

   import numpy as np
   from daoShm import shm
   
   # Create 10x10 array of float32
   data = np.zeros((10, 10), dtype=np.float32)
   
   # Create shared memory with name "/tmp/example.im.shm"
   shared_mem = shm("/tmp/example.im.shm", data)

Data arrays can be created with up to three axes.

Accessing Shared Memory
-----------------------

To access an existing shared memory segment:

.. code-block:: python

   from daoShm import shm
   
   # Open existing shared memory
   shared_mem = shm("/tmp/example.im.shm")
   
   # Get data from shared memory
   data = shared_mem.get_data()

Synchronization Methods
-----------------------

The system provides two synchronization methods:

1. **Semaphores**: Using the `daoShmWait` function
   
   .. code-block:: python
      
      # Wait for the next update
      data = shared_mem.get_data(check=True)

   .. code-block:: c

      daoShmWait(&image);                      // or daoShmWaitTimeout(&image, &until)

By default, the shared memory is created with 16 separate semaphores for use by separate processes:
the writer posts all of them, and each reader waits on a semaphore of its own. dao picks it at the
reader's first wait -- one no other reader waits on -- and keeps it for that handle until it is closed
or its process ends, even on a crash. The first wait is for the next write.

How dao knows which semaphores are taken: the reader's handle holds an OS lock for its semaphore,
which the OS releases with the handle or the process -- a lock on one byte of the SHM file, far past
its data (Linux: open file description lock; Windows: ``LockFileEx``), or on macOS a lock on a hidden
file next to the SHM (``.<file>.sem<n>``). ``daoShmClaimSem`` (Python: ``shm.sem``) gives a handle's
semaphore, ``daoShmSemInUse`` (``shm.sem_in_use(n)``) whether any reader waits on semaphore n.

The semaphores are named after the SHM file: ``<name>_sem00`` .. ``<name>_sem15`` and ``<name>_semlog`` for
``/tmp/<name>.im.shm`` (on Windows ``Local\DAO_<name>_semNN``). macOS limits semaphore names to 30 characters: there, a
longer name becomes ``<start of name>~<hash>_semNN``, the hash of the whole name, the same in every process.

A reader's semaphore is freed when its handle is closed: ``daoShmClose`` in C
(``daoShmReleaseSem`` gives it back without closing), and in the other languages when the
object is freed -- Python (``shm`` dropped or ``close()``), C++ (``Dao::Shm``,
``ShmIfce`` destructors), Rust (drop), Julia (garbage collection or ``dao.close``),
MATLAB (last reference cleared or ``close()``), JavaScript (garbage collection or ``close()``). Closing twice is harmless. In IPython, an
object shown as a result is kept by the output history: ``close()`` it.

Each thread that waits needs its own handle (``daoShmOpen``). A semaphore number can still be given
(``daoShmWaitSem(&image, 3)``, ``get_data(check=True, semNb=3)``), as before; dao warns when
another reader already waits on it, and automatic readers leave it alone. When all semaphores are
taken, a wait fails with an error rather than sharing one.

2. **Polling on Counter**: Using the `daoShmWaitForCounter` function
   
   .. code-block:: python
      
      # Wait for update using counter (spin)
      data = shared_mem.get_data(check=True, spin=True)



Cross-Platform Implementation
-----------------------------

The shared memory implementation varies by platform:

* **Linux/macOS**: Uses POSIX shared memory (`mmap`) and POSIX semaphores
* **Windows**: Uses Windows file mapping objects, file handles, and system semaphores

Metadata and Counters
---------------------

Each shared memory segment maintains several important counters:

* `cnt0`: Incremented each time the image is updated
* `cnt1`: In 3D rolling buffer images, indicates the last slice written
* `cnt2`: In event mode, records the number of events

Flags controlling or indicating the state of the shared memory are provided:
* `write`: 1 if the SHM is currently being written, and 0 otherwise. Useful for verifying the integrity of data copied from SHM

Timestamps are also recorded:

* `creation_time`: When the shared memory was created
* `last_access`: Last time the shared memory was accessed
* `atime`: Acquisition time with nanosecond precision

Accessing timestamp data:

.. code-block:: python

   # Get timestamp from shared memory
   timestamp = shared_mem.get_timestamp()

**Without opening an SHM.** ``daoShmInfo`` reads what an SHM file holds from its header,
with plain file reads: no mapping, no semaphore, no GPU attach, nothing written. It gives the
name, shape, type, FIFO depth, GPU or not, the counters and write time of the newest frame
(``DAO_SHM_INFO`` in ``dao.h``); two calls give the update rate. It is meant for lists of
SHMs: the viewers' lists, daoShmNetd's catalogue. It returns ``DAO_NOTREADY`` for a file absent,
still being created or truncated, and ``DAO_ERROR`` for a file that is not a dao SHM of this
layout.

.. code-block:: c

   DAO_SHM_INFO info;
   if (daoShmInfo("/tmp/shIm.im.shm", &info) == DAO_SUCCESS)
       printf("%u x %u, atype %u, cnt0 %lu\n", info.size[0], info.size[1], info.atype, info.cnt0);

.. code-block:: python

   import glob, dao
   for p in glob.glob("/tmp/*.im.shm"):
       i = dao.shm_info(p)                  # None: not ready, or not a dao SHM
       if i:
           print(p, i["shape"], i["dtype"], i["cnt0"], "GPU" if i["gpu"] else "")

.. code-block:: rust

   let i = dao::info("/tmp/shIm.im.shm")?;  // dao::Info: shape(), dtype(), cnt0, gpu, ...

Memory Layout
------------

The shared memory segment consists of:

1. The IMAGE_METADATA structure at the beginning
2. The actual data array
3. Optional keywords (for storing additional metadata)
4. Semaphores for synchronization

The SHM file stores its full path in the metadata, so a path can be at most
``DAO_SHM_NAME_LEN - 1`` (255) characters. Longer names are refused: ``daoShmCreate`` and
``daoShmOpen`` return ``DAO_ERROR``, and Python raises ``OSError``.

The metadata starts with a magic number and a layout version (``DAO_SHM_MAGIC``,
``DAO_SHM_LAYOUT_VERSION`` in ``dao.h``). ``daoShmOpen`` refuses an SHM with another layout
("created by an older dao ... recreate it") instead of misreading it. After upgrading to a dao
with a new layout, recreate the SHMs and rebuild every program that uses dao (C, C++, the MATLAB
mex, the Node.js addon); the Python, Julia and Rust bindings follow ``dao.h``. A program built against an **older**
dao cannot detect a newer SHM, so rebuild everything together.

**Creating an SHM that exists** (a writer restarting) never truncates its file in place: a
process mapping it would get ``SIGBUS`` on its next access. With the same size, the same file
is used, zeroed: its readers keep working and see the new writer's frames. With another size, a
new file takes its place: the processes mapping the old one keep it, intact, and
``daoShmIsStale`` tells them to open the new one.

Closing Shared Memory
---------------------

To properly clean up resources:

.. code-block:: python

   # Close the shared memory
   shared_mem.close()

Additionally, the `__del__` method ensures resources are freed when the object is garbage collected.

FIFO (Circular Buffer) Mode
---------------------------

.. warning::

   FIFO mode is **experimental** and is **not enabled by default**.  A standard shared memory
   segment has a FIFO depth of 1 (single-frame behaviour).  When a depth greater than 1 is
   requested, the **new FIFO-specific API must be used** — mixing legacy direct array access with a
   depth-N segment will produce undefined behaviour.

The DAO shared memory system supports an optional FIFO (circular buffer) mode that retains the last
*N* frames inside a single shared memory object.  This is useful when the reader may occasionally
stall, or when historical frames need to be inspected.

See :doc:`fifo` for a complete description of the FIFO API, memory layout, and usage examples.

ZeroMQ Integration
------------------

The shared memory system can optionally integrate with ZeroMQ for network communication:

.. code-block:: python

   # Configure shared memory with publishing
   shared_mem = shm("/tmp/example.im.shm", data, pubPort=5555)
   
   # Enable publishing
   shared_mem.pubEnable = True
   shared_mem.pubThread.start()
   
   # On another machine, subscribe
   remote_shm = shm(subPort=5555, subHost='hostname')
   remote_shm.subEnable = True
   remote_shm.subThread.start()

C++ Interface
-------------

For C++ developers, including the ``daoShm.hpp`` header provides access
to the following shared memory interface:

.. code-block:: cpp

   // Create a shared memory segment (depth=1 by default; use depth>1 for FIFO mode).
   Dao::Shm(const std::string &name, const Dao::Shape &shape, T *frame = nullptr,
            uint32_t depth = 1);

   // Open an existing shared memory segment.
   Dao::Shm(const std::string &name);

   // Write frame to shared memory (copies data and publishes in one call).
   Dao::Shm::set_frame(const T *frame);

   // Get the newest frame (with optional synchronization).
   T* Dao::Shm::get_frame(Dao::ShmSync sync);
   T* Dao::Shm::get_frame();

   // FIFO-mode reading (see fifo.rst for full details).
   T* Dao::Shm::get_next_frame(bool wait, int_fast8_t &status);
   T* Dao::Shm::get_next_frame(bool wait, int_fast8_t &status, uint64_t &cnt0);
   T* Dao::Shm::get_arbitrary_frame(uint32_t segment_idx);
   int_fast8_t Dao::Shm::check_segment_overwrite();

   // In-place writing: obtain a pointer to the next writable segment,
   // write into it directly, then publish it explicitly.
   T* Dao::Shm::get_write_frame();
   void Dao::Shm::set_frame_id(uint64_t frameId);
   void Dao::Shm::finalise_frame(std::optional<uint64_t> frameId = std::nullopt);

Information on the full C++ interface can be found in the Doxygen documentation.

Writing In-Place
~~~~~~~~~~~~~~~~

In addition to ``set_frame()``, which copies a complete frame into shared
memory and publishes it in one call, the C++ interface also allows a caller
to write directly into the next writable segment without an intermediate
buffer or copy:

.. code-block:: cpp

   // Get a pointer to the next unpublished segment
   float *buf = shm.get_write_frame();

   // Write directly into shared memory
   for (size_t i = 0; i < shm.get_element_count(); i++)
       buf[i] = compute_value(i);

   // Optionally tag the segment with an application-defined frame ID
   shm.set_frame_id(my_frame_counter);

   // Publish: timestamps the segment, advances the FIFO, and posts
   // semaphores so readers can pick it up
   shm.finalise_frame();

   // set_frame_id() can also be passed directly to finalise_frame():
   shm.finalise_frame(my_frame_counter);

.. warning::

   ``get_write_frame()``, ``set_frame_id()``, and ``finalise_frame()`` are
   **not thread-safe with respect to each other**. They assume a single
   writer per shared memory object. If multiple threads compute into
   different portions of the *same* segment (e.g. lane-partitioned MVM
   output), only **one** thread should call ``get_write_frame()`` per
   frame — after a synchronization barrier ensures every thread is working
   on the same segment — and only **one** thread (typically a dedicated
   "mover" or coordinator) should call ``finalise_frame()``, once all
   contributing threads have finished writing. Calling ``get_write_frame()``
   independently from multiple threads without such coordination can
   return different segment indices to different threads if a publish
   happens between calls, leading to writes landing in inconsistent
   segments.

C Interface
-----------

Both the C++ and Python interfaces are lightweight wrappers around the C library functions. For C developers, the following key functions are available:

.. code-block:: c

   // Create a standard (depth-1) shared memory segment
   int_fast8_t daoShmImageCreate(IMAGE *image, const char *name, long naxis, uint32_t *size,
                                uint8_t atype, int shared, int NBkw);

   // Create a FIFO shared memory segment with depth N (experimental)
   int_fast8_t daoShmImageCreate_FIFO(IMAGE *image, const char *name, long naxis, uint32_t *size,
                                      uint8_t atype, int shared, int NBkw, uint32_t fifo_size);

   // Access an existing shared memory segment
   int_fast8_t daoShmShm2Img(const char *name, IMAGE *image);

   // Write data to shared memory (advances the FIFO automatically)
   int_fast8_t daoShmImage2Shm(void *im, uint32_t nbVal, IMAGE *image);

   // Partial writes and reads (see "Partial writes and reads" below)
   int_fast8_t daoShmSetDataPart(IMAGE *image, char *im, uint32_t nbVal, uint32_t position,
                                 uint16_t packetId, uint16_t packetTotal, uint64_t frameNumber);
   int_fast8_t daoShmSetDataPartFinalize(IMAGE *image);
   int_fast8_t daoShmWaitPart(IMAGE *image, uint64_t frameNumber, uint16_t packetId,
                              const struct timespec *timeout, int64_t spin_ns, void **segment_ptr);
   int_fast8_t daoShmCheckPart(IMAGE *image, uint64_t frameNumber, uint16_t packetId, void **segment_ptr);
   void *daoShmWriteFrame(IMAGE *image);
   int_fast8_t daoShmAnnouncePart(IMAGE *image, uint16_t packetId, uint64_t frameNumber);
   int_fast8_t daoShmSetPartLayout(IMAGE *image, const uint32_t *start, uint32_t nPackets);
   int_fast8_t daoShmSetPartLayoutUniform(IMAGE *image, uint32_t nPackets, uint32_t firstId);
   int_fast8_t daoShmGetPartRange(IMAGE *image, uint16_t packetId, uint32_t *position, uint32_t *nbVal);
   int_fast8_t daoShmWaitPartRange(IMAGE *image, uint64_t frameNumber, uint16_t packetId,
                                   const struct timespec *timeout, int64_t spin_ns, void **segment_ptr,
                                   uint32_t *position, uint32_t *nbVal);

   // Wait for updates
   int_fast8_t daoShmWaitForSemaphore(IMAGE *image, int32_t semNb);
   int_fast8_t daoShmWaitForCounter(IMAGE *image);

   // FIFO reading (experimental – see fifo.rst for full details)
   int_fast8_t daoShmGetNewestSegment(IMAGE *image, void **ptr, uint32_t *idx, uint64_t *cnt0);
   int_fast8_t daoShmGetNextSegment(IMAGE *image, void **ptr, uint32_t *idx, uint64_t *cnt0);
   int_fast8_t daoShmWaitForNextSegment(IMAGE *image);
   int_fast8_t daoShmGetArbitrarySegment(IMAGE *image, void **ptr, uint_fast32_t fifo_idx);
   int_fast8_t daoShmCheckSegmentOverwrite(IMAGE *image);
   int_fast8_t daoShmResetTail(IMAGE *image, uint32_t *idx, uint64_t *cnt0);

   // Clean up
   int_fast8_t daoShmCloseShm(IMAGE *image);

Information on the complete C interface can be found in the Doxygen documentation.

Partial writes and reads
------------------------

A frame can be written in packets (camera lines, network packets) and read packet by packet while the rest of the frame is
still being written, e.g. to process the first lines of a frame during the camera readout.

The writer gives every packet its id and the frame number (the same for all the packets of a frame), then publishes the
frame. Readers can wait for packets with an id below ``DAO_PART_MAX`` (2024); the packets past it are written but cannot be
waited for:

.. code-block:: c

   for (uint16_t p = 1; p <= nPackets; p++)
   {
       // nbVal values at element offset position of the frame
       daoShmSetDataPart(image, (char *)buf, nbVal, position, p, nPackets, frame);
   }
   daoShmSetDataPartFinalize(image);   // counters, timestamp, semaphores: the frame is complete

A reader waits for each packet of the frame it processes:

.. code-block:: c

   void *frameStart;
   struct timespec deadline;           // absolute, CLOCK_REALTIME, as daoShmWaitSemTimeout; NULL: forever
   for (uint16_t p = 1; p <= nPackets; p++)
   {
       int r = daoShmWaitPart(image, frame, p, &deadline, spinNs, &frameStart);
       if (r == DAO_OVERWRITE)         // the writer is already past this packet: a frame late
       {
           break;
       }
       if (r != DAO_SUCCESS)           // DAO_TIMEOUT, DAO_ERROR
       {
           break;
       }
       // frameStart: the frame (FIFO slot) holding the packet, at its own position in it
   }

``spinNs`` chooses how the reader waits:

* ``0``: it sleeps at once. On Linux the thread sleeps on a futex until the writer announces the packet: a few us to wake
  up (the scheduler), no CPU while waiting.
* ``-1``: it spins until the packet is there (or the deadline): the lowest latency (hundreds of ns), one core at 100 %.
* ``N`` > 0: it spins up to N ns, then sleeps as with 0. With N a bit longer than the time between two packets, the reader
  gets the spin latency during a frame readout and uses no CPU between frames.

The writer is the same in the three cases.

Measured on Linux without RT priority (another process writes 30 packets 30 us apart, then pauses 1 ms between frames;
latency from the packet write to the reader's return):

.. list-table::
   :header-rows: 1

   * - ``spinNs``
     - median
     - p99
     - reader CPU
   * - ``0`` (futex)
     - 2.3 us
     - 78 us
     - 2 %
   * - ``-1`` (spin)
     - 0.14 us
     - 0.85 us
     - 100 %
   * - ``50000`` (spin, then futex)
     - 0.13 us
     - 57 us
     - 43 %

With spin-then-sleep, the first packet of a frame comes after the pause between frames, when the reader already sleeps:
it costs a futex wake-up (1 packet in 30 here, hence the p99). A writer call costs about 20 ns when no reader sleeps. The
sleeping tails come from the scheduler: RT priority and an isolated core shorten them.

``daoShmCheckPart`` gives the same answer without waiting (``DAO_NOTREADY`` if the packet is not written yet). Calling it
again after copying a packet tells whether the writer overwrote it during the copy.

Python (``set_data_part``, ``set_data_part_finalize``, ``wait_part``, ``check_part``) and Rust (``set_data_part``,
``set_data_part_finalize``, ``wait_part``, ``check_part``) have the same functions:

.. code-block:: python

   res, frame_view = shm.wait_part(frame, packet, timeout=1.0, spin_ns=50000)
   if res == shm.DAO_SUCCESS:
       lines = frame_view[row0:row0 + 8].copy()

Notes:

* Without a packet table (below), a packet is announced by its first ``daoShmSetDataPart`` call of the frame: a writer
  that writes a packet in several calls (line by line) announces it at its first line. With a table, it is announced by
  the write that reaches its end.
* The writer only makes a system call when a reader sleeps on the packet, never for spinning readers. On macOS and
  Windows a sleeping reader polls (every 20 us on macOS).
* While a reader sleeps, the top bit (``DAO_PART_WAITER``) of ``md.lastNbArray[packet]`` is set: code reading that array
  directly masks it (``md.lastNbArray[k] & ~DAO_PART_WAITER``).
* A SHM never written by parts holds frame number 0 for every packet: a writer starting at frame 0 makes the first
  frame look ready before it is written. Start at 1.
* GPU SHMs do not support partial writes, and ``daoShmNetd`` replicates whole frames only (not the packet table).

Packet table
^^^^^^^^^^^^

``daoShmWaitPart`` tells *when* a packet is there, not *where* it is in the frame. The writer can describe it in the SHM
header, once (and again between two frames when the geometry changes: ROI, lines per packet): packet ``id`` covers the
elements ``[start[id], start[id+1])`` of the frame. Packets may have any size, be in any order in the frame, and be
numbered from 0 or 1 (an id with nothing in it has ``start[id] == start[id+1]``).

.. code-block:: c

   // writer
   uint32_t start[nPackets + 1];                      // element offsets, not decreasing
   daoShmSetPartLayout(image, start, nPackets);       // ids 0 .. nPackets-1
   daoShmSetPartLayoutUniform(image, 30, 1);          // or: 30 equal packets, ids 1 .. 30

   // reader: the packet and where it is
   uint32_t pos, nb;
   int r = daoShmWaitPartRange(image, frame, id, &deadline, spinNs, &frameStart, &pos, &nb);
   // r == DAO_NOTREADY at once: the SHM has no packet table, read whole frames
   // the packet: elements pos .. pos + nb - 1 of frameStart

A writer that computes a frame in place (a processing stage) takes the frame being written with ``daoShmWriteFrame``
(the next FIFO slot), writes a packet into it, announces it with ``daoShmAnnouncePart(image, id, frame)`` (no copy),
and publishes the frame with ``daoShmSetDataPartFinalize`` (Python: ``write_frame()``, ``announce_part``).

``daoShmGetPartRange(image, id, &pos, &nb)`` gives the range alone (``DAO_NOTREADY``: no table), ``daoShmInfo`` the
number of packets of the table (``part_count``). With a table, ``daoShmSetDataPart`` announces a packet when a write reaches
its end, so a camera may write a packet line by line. A SHM without a table works as before: whole frames, or
``daoShmWaitPart`` without positions.

Python: ``shm.set_part_layout(start)``, ``shm.set_part_layout_uniform(n, first_id)``, ``shm.get_part_range(id)``
(``None``: no table), ``shm.wait_part_range(frame, id, timeout, spin_ns)`` (``(result, view, pos, nb)``). Rust:
``set_part_layout``, ``set_part_layout_uniform``, ``part_range`` (``Option<Range>``), ``wait_part_range``.

The table is in ``IMAGE_METADATA`` (``partCount``, ``partStart``, about 8 KB per FIFO slot): SHM layout 3 (Linux, Windows),
4 (macOS). SHMs and programs of the previous layout are refused with a message ("recreate it, or rebuild this
program"): rebuild every program against this daoBase and recreate the SHMs.
