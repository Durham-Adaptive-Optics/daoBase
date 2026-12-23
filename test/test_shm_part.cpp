/**
 * @file test_shm_part.cpp
 * @brief Partial writes and reads: daoShmSetDataPart, daoShmCheckPart,
 * daoShmWaitPart (bounds, overwrite detection, timeout, a writer process
 * feeding a reader process packet by packet, FIFO SHMs)
 */
#include <gtest/gtest.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <sys/mman.h>
#include <unistd.h>
#include <time.h>
#include <string>
#include <vector>
#include "dao.h"

namespace
{
/**
 * @brief Unique SHM path for one test. Kept short: libdao names the
 * semaphores <name>_semNN, and macOS limits semaphore names to 31 characters
 */
std::string shmPath(const char *tag)
{
    return "/tmp/tp" + std::string(tag) + std::to_string(getpid()) + ".im.shm";
}

/** @brief Absolute CLOCK_REALTIME deadline dt seconds from now */
struct timespec deadline(double dt)
{
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    int64_t ns = (int64_t)t.tv_sec * 1000000000LL + t.tv_nsec + (int64_t)(dt * 1e9);
    t.tv_sec = ns / 1000000000LL;
    t.tv_nsec = ns % 1000000000LL;
    return t;
}

/** @brief CLOCK_MONOTONIC in s */
double now()
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + 1e-9 * t.tv_nsec;
}

/** @brief A ROWS x COLS uint16 SHM, removed at the end of the test */
struct PartShm
{
    static const uint32_t ROWS = 240;
    static const uint32_t COLS = 240;
    IMAGE img{};
    std::string path;

    PartShm(const char *tag, uint32_t fifo = 1) : path(shmPath(tag))
    {
        uint32_t size[2] = { COLS, ROWS };
        int r = fifo > 1
            ? daoShmCreateFifo(&img, path.c_str(), 2, size, _DATATYPE_UINT16, 1, 0, fifo)
            : daoShmCreate(&img, path.c_str(), 2, size, _DATATYPE_UINT16, 1, 0);
        EXPECT_EQ(r, DAO_SUCCESS);
    }
    ~PartShm()
    {
        daoShmClose(&img);
        unlink(path.c_str());
    }
};
}

TEST(ShmPart, RejectsOutOfRange)
{
    PartShm s("range");
    std::vector<uint16_t> line(PartShm::COLS, 1);
    // past lastNbArray: written (GigE frames have more packets), not waitable
    line[0] = 42;
    EXPECT_EQ(daoShmSetDataPart(&s.img, (char *)line.data(), PartShm::COLS, 0, DAO_PART_MAX, 1, 1), DAO_SUCCESS);
    EXPECT_EQ(s.img.array.UI16[0], 42);
    EXPECT_EQ(daoShmWaitPart(&s.img, 1, DAO_PART_MAX, NULL, 0, NULL), DAO_ERROR);
    EXPECT_EQ(daoShmSetDataPart(&s.img, (char *)line.data(), PartShm::COLS,
        PartShm::ROWS * PartShm::COLS - 10, 1, 1, 1), DAO_ERROR);
    EXPECT_EQ(daoShmCheckPart(&s.img, 1, DAO_PART_MAX, NULL), DAO_ERROR);
    EXPECT_EQ(daoShmSetDataPart(&s.img, (char *)line.data(), PartShm::COLS, 0, DAO_PART_MAX - 1, 1, 1), DAO_SUCCESS);
}

TEST(ShmPart, CheckReadyThenOverwritten)
{
    PartShm s("check");
    std::vector<uint16_t> line(PartShm::COLS, 7);
    void *seg = NULL;

    EXPECT_EQ(daoShmCheckPart(&s.img, 5, 1, &seg), DAO_NOTREADY);
    ASSERT_EQ(daoShmSetDataPart(&s.img, (char *)line.data(), PartShm::COLS, 0, 1, 2, 5), DAO_SUCCESS);
    ASSERT_EQ(daoShmCheckPart(&s.img, 5, 1, &seg), DAO_SUCCESS);
    EXPECT_EQ(seg, (void *)s.img.array.UI16);
    EXPECT_EQ(((uint16_t *)seg)[0], 7);
    EXPECT_EQ(daoShmCheckPart(&s.img, 5, 2, NULL), DAO_NOTREADY);   // other packet not written yet

    uint64_t cnt0 = s.img.md[0].cnt0;
    ASSERT_EQ(daoShmSetDataPartFinalize(&s.img), DAO_SUCCESS);
    EXPECT_EQ(s.img.md[0].cnt0, cnt0 + 1);

    // frame 6 rewrites packet 1: frame 5's packet 1 is gone
    ASSERT_EQ(daoShmSetDataPart(&s.img, (char *)line.data(), PartShm::COLS, 0, 1, 2, 6), DAO_SUCCESS);
    EXPECT_EQ(daoShmCheckPart(&s.img, 5, 1, NULL), DAO_OVERWRITE);
    EXPECT_EQ(daoShmWaitPart(&s.img, 5, 1, NULL, 0, NULL), DAO_OVERWRITE);
    EXPECT_EQ(daoShmCheckPart(&s.img, 7, 1, NULL), DAO_NOTREADY);
}

TEST(ShmPart, WaitTimesOut)
{
    PartShm s("tmo");
    struct timespec t = deadline(0.05);
    double t0 = now();
    EXPECT_EQ(daoShmWaitPart(&s.img, 1, 3, &t, 0, NULL), DAO_TIMEOUT);
    double dt = now() - t0;
    EXPECT_GE(dt, 0.045);
    EXPECT_LT(dt, 0.5);
    // spinning only, and spinning past the deadline: the deadline wins
    for (int64_t spin : { (int64_t)-1, (int64_t)1000000000 })
    {
        t = deadline(0.02);
        t0 = now();
        EXPECT_EQ(daoShmWaitPart(&s.img, 1, 3, &t, spin, NULL), DAO_TIMEOUT);
        dt = now() - t0;
        EXPECT_GE(dt, 0.018);
        EXPECT_LT(dt, 0.2);
    }
    // the waiter flag it left is not part of the frame number
    EXPECT_EQ(daoShmCheckPart(&s.img, 0, 3, NULL), DAO_SUCCESS);
}

/**
 * @brief A writer process sends NFRAMES frames of NPKT packets (8 lines
 * each, line by line like a camera readout, 200 us per packet); the reader
 * waits for each packet (spin_ns as daoShmWaitPart) and checks its content.
 * With table, the SHM has a packet table (ids from 1): the reader takes the
 * packet's range from it (daoShmWaitPartRange) and checks the last line too,
 * which the writer writes 20 us after the first: a packet is announced by its
 * last line, not its first
 */
static void writerReader(uint32_t fifo, int64_t spin, bool table = false)
{
    const uint32_t NFRAMES = 40, LINES = 8, NPKT = PartShm::ROWS / LINES;
    PartShm s(table ? "pt" : fifo > 1 ? "pf" : spin == 0 ? "p0" : spin < 0 ? "ps" : "ph", fifo);
    if (table)
    {
        ASSERT_EQ(daoShmSetPartLayoutUniform(&s.img, NPKT, 1), DAO_SUCCESS);
    }

    pid_t pid = fork();
    ASSERT_GE(pid, 0);
    if (pid == 0)
    {
        IMAGE w{};
        if (daoShmOpen(s.path.c_str(), &w) != DAO_SUCCESS)
        {
            _exit(2);
        }
        std::vector<uint16_t> line(PartShm::COLS);
        usleep(50000);   // let the reader start waiting
        for (uint32_t f = 1; f <= NFRAMES; f++)
        {
            for (uint32_t p = 1; p <= NPKT; p++)
            {
                for (uint32_t l = 0; l < LINES; l++)
                {
                    uint32_t row = (p - 1) * LINES + l;
                    for (uint32_t c = 0; c < PartShm::COLS; c++)
                    {
                        line[c] = (uint16_t)(f * 1000 + row);
                    }
                    daoShmSetDataPart(&w, (char *)line.data(), PartShm::COLS, row * PartShm::COLS,
                        (uint16_t)p, (uint16_t)NPKT, f);
                    if (table && l == 0)
                    {
                        usleep(20);   // the rest of the packet comes later
                    }
                }
                usleep(200);
            }
            daoShmSetDataPartFinalize(&w);
        }
        _exit(0);
    }

    struct rusage r0, r1;
    getrusage(RUSAGE_SELF, &r0);
    double t0 = now();
    uint32_t bad = 0, late = 0;
    for (uint32_t f = 1; f <= NFRAMES; f++)
    {
        for (uint32_t p = 1; p <= NPKT; p++)
        {
            void *seg = NULL;
            struct timespec t = deadline(2.0);
            uint32_t pos = 0, nb = 0;
            int r = table
                ? daoShmWaitPartRange(&s.img, f, (uint16_t)p, &t, spin, &seg, &pos, &nb)
                : daoShmWaitPart(&s.img, f, (uint16_t)p, &t, spin, &seg);
            if (r == DAO_OVERWRITE)
            {
                late++;
                continue;
            }
            ASSERT_EQ(r, DAO_SUCCESS) << "frame " << f << " packet " << p;
            // the first line of the packet is there (the packet is announced
            // by its first write)
            uint32_t row = (p - 1) * LINES;
            if (((uint16_t *)seg)[row * PartShm::COLS] != (uint16_t)(f * 1000 + row))
            {
                bad++;
            }
            if (table)
            {
                uint32_t last = row + LINES - 1;
                if (pos != row * PartShm::COLS || nb != LINES * PartShm::COLS
                    || ((uint16_t *)seg)[last * PartShm::COLS] != (uint16_t)(f * 1000 + last))
                {
                    bad++;
                }
            }
        }
    }
    double wall = now() - t0;
    getrusage(RUSAGE_SELF, &r1);
    double cpu = (r1.ru_utime.tv_sec - r0.ru_utime.tv_sec) + 1e-6 * (r1.ru_utime.tv_usec - r0.ru_utime.tv_usec)
        + (r1.ru_stime.tv_sec - r0.ru_stime.tv_sec) + 1e-6 * (r1.ru_stime.tv_usec - r0.ru_stime.tv_usec);

    int status = 0;
    waitpid(pid, &status, 0);
    EXPECT_TRUE(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    EXPECT_EQ(bad, 0u);
    EXPECT_EQ(late, 0u);
    printf("fifo %u spin %lld: %u packets in %.3f s, reader CPU %.1f %%, late %u, bad %u\n", fifo,
        (long long)spin, NFRAMES * NPKT, wall, 100.0 * cpu / wall, late, bad);
#if defined(__linux__)
    if (fifo == 1 && spin == 0)
    {
        EXPECT_LT(cpu / wall, 0.5);   // sleeps between packets instead of spinning
    }
#endif
}

TEST(ShmPart, WriterProcessReaderProcess)
{
    writerReader(1, 0);
}

TEST(ShmPart, WriterProcessReaderProcessFifo)
{
    writerReader(4, 0);
}

TEST(ShmPart, WriterProcessReaderProcessSpin)
{
    writerReader(1, -1);
}

TEST(ShmPart, WriterProcessReaderProcessSpinThenSleep)
{
    writerReader(1, 50000);
}

TEST(ShmPart, WriterProcessReaderProcessTable)
{
    writerReader(1, 0, true);
}

TEST(ShmPart, PacketTable)
{
    PartShm s("tbl");
    const uint32_t N = PartShm::ROWS * PartShm::COLS;
    uint32_t pos = 0, nb = 0;

    // no table: positions unknown
    EXPECT_EQ(daoShmGetPartRange(&s.img, 1, &pos, &nb), DAO_NOTREADY);
    EXPECT_EQ(daoShmWaitPartRange(&s.img, 1, 1, NULL, 0, NULL, &pos, &nb), DAO_NOTREADY);

    // uniform, ids from 1: id 0 is empty
    ASSERT_EQ(daoShmSetPartLayoutUniform(&s.img, 4, 1), DAO_SUCCESS);
    EXPECT_EQ(s.img.md[0].partCount, 5u);
    ASSERT_EQ(daoShmGetPartRange(&s.img, 0, &pos, &nb), DAO_SUCCESS);
    EXPECT_EQ(nb, 0u);
    ASSERT_EQ(daoShmGetPartRange(&s.img, 1, &pos, &nb), DAO_SUCCESS);
    EXPECT_EQ(pos, 0u);
    EXPECT_EQ(nb, N / 4);
    ASSERT_EQ(daoShmGetPartRange(&s.img, 4, &pos, &nb), DAO_SUCCESS);
    EXPECT_EQ(pos + nb, N);
    EXPECT_EQ(daoShmGetPartRange(&s.img, 5, &pos, &nb), DAO_ERROR);   // past the table

    // any sizes, ids from 0
    uint32_t start[4] = { 0, 100, 100, 5000 };
    ASSERT_EQ(daoShmSetPartLayout(&s.img, start, 3), DAO_SUCCESS);
    ASSERT_EQ(daoShmGetPartRange(&s.img, 2, &pos, &nb), DAO_SUCCESS);
    EXPECT_EQ(pos, 100u);
    EXPECT_EQ(nb, 4900u);

    // refused, the table kept
    uint32_t down[3] = { 0, 200, 100 };
    EXPECT_EQ(daoShmSetPartLayout(&s.img, down, 2), DAO_ERROR);
    uint32_t past[2] = { 0, N + 1 };
    EXPECT_EQ(daoShmSetPartLayout(&s.img, past, 1), DAO_ERROR);
    EXPECT_EQ(daoShmSetPartLayoutUniform(&s.img, DAO_PART_MAX, 1), DAO_ERROR);
    EXPECT_EQ(s.img.md[0].partCount, 3u);

    // daoShmInfo sees it
    DAO_SHM_INFO info;
    ASSERT_EQ(daoShmInfo(s.path.c_str(), &info), DAO_SUCCESS);
    EXPECT_EQ(info.part_count, 3u);

    // removed
    ASSERT_EQ(daoShmSetPartLayout(&s.img, NULL, 0), DAO_SUCCESS);
    EXPECT_EQ(daoShmGetPartRange(&s.img, 1, &pos, &nb), DAO_NOTREADY);
}

TEST(ShmPart, PacketAnnouncedAtItsEnd)
{
    PartShm s("end");
    std::vector<uint16_t> line(PartShm::COLS, 3);
    ASSERT_EQ(daoShmSetPartLayoutUniform(&s.img, PartShm::ROWS / 8, 1), DAO_SUCCESS);   // 8 lines per packet

    // packet 2 = lines 8..15, written line by line: announced by line 15
    for (uint32_t row = 8; row < 15; row++)
    {
        ASSERT_EQ(daoShmSetDataPart(&s.img, (char *)line.data(), PartShm::COLS, row * PartShm::COLS, 2, 30, 1),
            DAO_SUCCESS);
        EXPECT_EQ(daoShmCheckPart(&s.img, 1, 2, NULL), DAO_NOTREADY) << "after line " << row;
    }
    ASSERT_EQ(daoShmSetDataPart(&s.img, (char *)line.data(), PartShm::COLS, 15 * PartShm::COLS, 2, 30, 1),
        DAO_SUCCESS);
    EXPECT_EQ(daoShmCheckPart(&s.img, 1, 2, NULL), DAO_SUCCESS);

    // without a table: announced by its first write, as before
    ASSERT_EQ(daoShmSetPartLayout(&s.img, NULL, 0), DAO_SUCCESS);
    ASSERT_EQ(daoShmSetDataPart(&s.img, (char *)line.data(), PartShm::COLS, 16 * PartShm::COLS, 3, 30, 1),
        DAO_SUCCESS);
    EXPECT_EQ(daoShmCheckPart(&s.img, 1, 3, NULL), DAO_SUCCESS);
}

TEST(ShmPart, OldLayoutRefused)
{
    {
        PartShm s("old");
        s.img.md[0].layout = DAO_SHM_LAYOUT_VERSION - 1;   // as a SHM made by the previous dao
        msync(s.img.md, sizeof(IMAGE_METADATA), MS_SYNC);
        IMAGE r{};
        EXPECT_NE(daoShmOpen(s.path.c_str(), &r), DAO_SUCCESS);
        DAO_SHM_INFO info;
        EXPECT_EQ(daoShmInfo(s.path.c_str(), &info), DAO_ERROR);
        s.img.md[0].layout = DAO_SHM_LAYOUT_VERSION;      // so that its close is normal
    }
}

TEST(ShmPart, AnnounceInPlace)
{
    PartShm s("inp");
    uint16_t *f = (uint16_t *)daoShmWriteFrame(&s.img);
    ASSERT_EQ((void *)f, (void *)s.img.array.UI16);       // depth 1: the only frame
    f[5] = 77;
    EXPECT_EQ(daoShmCheckPart(&s.img, 4, 2, NULL), DAO_NOTREADY);
    ASSERT_EQ(daoShmAnnouncePart(&s.img, 2, 4), DAO_SUCCESS);
    void *seg = NULL;
    ASSERT_EQ(daoShmCheckPart(&s.img, 4, 2, &seg), DAO_SUCCESS);
    EXPECT_EQ(((uint16_t *)seg)[5], 77);
    EXPECT_EQ(daoShmAnnouncePart(&s.img, DAO_PART_MAX, 4), DAO_ERROR);

    // FIFO: the next slot
    PartShm q("inq", 3);
    uint16_t *g = (uint16_t *)daoShmWriteFrame(&q.img);
    EXPECT_EQ((void *)g, (void *)(q.img.array.UI16 + q.img.md[0].nelement * ((q.img.md[0].fifo_last_written + 1) % 3)));
}
