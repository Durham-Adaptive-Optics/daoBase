/**
 * @file    dao.h
 * @brief   Durham AO RTC SHM library
 *
 * Durham AO RTC Shared memory library description file. Inspired by ImageStreamIO
 *
 * @author  S. Cetre
 * @date    23/06/2022
 *
 */

#ifndef _DAO_H
#define _DAO_H

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <time.h>

#ifdef _WIN32
#include <windows.h>
#include <time.h>
#else
#include <unistd.h>
#include <sys/types.h>
#include <unistd.h>
#include <semaphore.h>
#endif

#ifdef __APPLE__
#include <stdatomic.h>
#endif

#ifdef _WIN32
#define DLL_EXPORT __declspec(dllexport)
#else
#define DLL_EXPORT
#endif

#if defined(__GNUC__) || defined(__clang__)
#define DAO_MAYBE_UNUSED __attribute__((unused))
#else
#define DAO_MAYBE_UNUSED
#endif

 // BOTH old and new log system are available and maintained
 // New Log System
#define LOG_LEVEL_ERROR 0
#define LOG_LEVEL_WARNING 1
#define LOG_LEVEL_INFO 2
#define LOG_LEVEL_DEBUG 3
#define LOG_LEVEL_TRACE 4

#define DEFAULT_LOG_LEVEL LOG_LEVEL_INFO

#ifdef __cplusplus
extern "C" {
    #endif

    char* daoBaseGetTimeStamp();
    void daoLog(int log_level, const char* format, ...);
    void daoLogError(const char* format, ...);
    void daoLogPrint(const char* format, ...);
    void daoLogWarning(const char* format, ...);
    void daoLogInfo(const char* format, ...);
    void daoLogDebug(const char* format, ...);
    void daoLogTrace(const char* format, ...);
    void daoLogSetLevel(int log_level);

    #ifdef __cplusplus
}
#endif

// original Log System
/** Size of the SHM name fields (IMAGE.name, IMAGE_METADATA.name): the longest
 * SHM path dao accepts is DAO_SHM_NAME_LEN - 1 characters. */
#define DAO_SHM_NAME_LEN 256

/** First bytes of every SHM (IMAGE_METADATA.magic, .layout): an SHM made by a dao
 * with another layout is refused instead of being misread. Bump the version
 * whenever IMAGE_METADATA or IMAGE_KEYWORD change. The unversioned layout of
 * earlier releases (80-byte name first) counts as version 1. */
#define DAO_SHM_MAGIC          0x4D485344u   /**< 'DSHM' */
#ifdef __APPLE__
#define DAO_SHM_LAYOUT_VERSION 4u   /* 3: 16 semaphore counters (IMAGE_NB_SEMAPHORE), not 10; 4: packet table */
#else
#define DAO_SHM_LAYOUT_VERSION 3u   /* the semaphore counters exist on macOS only; 3: packet table */
#endif

#define DAO_SUCCESS     0
#define DAO_ERROR       1
#define DAO_TIMEOUT     -1
#define DAO_OVERWRITE   -2
#define DAO_NOTREADY    -3

/** md.lastNbArray entries: packets below it can be waited for (daoShmWaitPart)
 * and described in the packet table (md.partStart); daoShmSetDataPart writes
 * the packets past it without announcing them */
#define DAO_PART_MAX    2024
/** Set in md.lastNbArray[packet] while a reader sleeps in daoShmWaitPart:
 * the writer only wakes readers when it is set (one syscall per packet that
 * has a reader waiting, none otherwise). Mask it when reading the array
 * directly: md.lastNbArray[k] & ~DAO_PART_WAITER */
#define DAO_PART_WAITER (1ULL << 63)

#define DAO_WARNING 0
#define DAO_INFO 1
#define DAO_DEBUG 2
#define DAO_TRACE 3

#define ANSI_COLOR_RED      "\x1b[31m"
#define ANSI_COLOR_ORANGE   "\x1b[38;5;208m"
#define ANSI_COLOR_GREEN    "\x1b[32m"
#define ANSI_COLOR_YELLOW   "\x1b[33m"
#define ANSI_COLOR_BLUE     "\x1b[34m"
#define ANSI_COLOR_RESET     "\x1b[0m"

#ifdef _WIN32
// Need to find an equivalent way to get the filename with MSVC
#define __FILENAME__ __FILE__
#else
#define __FILENAME__ (__builtin_strrchr(__FILE__, '/') ? __builtin_strrchr(__FILE__, '/') + 1 : __FILE__)
#endif

// This is a per-translation-unit static, not a true global: including this
// header gives every .c/.cpp file its own private copy, so daoSetLogLevel()
// only affects the TU it's called from. Some TUs never touch it (no
// daoInfo/daoDebug/etc. calls), hence DAO_MAYBE_UNUSED.
static int daoLogLevel DAO_MAYBE_UNUSED = 0; // default 0 (warning+error)

#define daoError(fmt, ...) fprintf(stderr, ANSI_COLOR_RESET ANSI_COLOR_BLUE "%s " ANSI_COLOR_RESET ANSI_COLOR_RED "[error]" ANSI_COLOR_RESET " %s:%d: " fmt, daoBaseGetTimeStamp(), __FUNCTION__, __LINE__, ##__VA_ARGS__)
#define	daoPrint(fmt, ...) \
            do { fprintf(stdout, "%s:%d: " fmt, __FUNCTION__, __LINE__, ##__VA_ARGS__); } while(0)
#define	daoWarning(fmt, ...) \
            do { if (daoLogLevel>=DAO_WARNING) fprintf(stdout, ANSI_COLOR_RESET ANSI_COLOR_BLUE "%s " ANSI_COLOR_RESET ANSI_COLOR_ORANGE "[warning]" ANSI_COLOR_RESET " %s:%s:%d: " fmt, daoBaseGetTimeStamp(), __FILENAME__, __FUNCTION__, __LINE__, ##__VA_ARGS__); } while(0)
#define	daoInfo(fmt, ...) \
            do { if (daoLogLevel>=DAO_INFO) fprintf(stdout,  ANSI_COLOR_RESET ANSI_COLOR_BLUE "%s " ANSI_COLOR_RESET ANSI_COLOR_GREEN "[info]" ANSI_COLOR_RESET " %s:%s:%d: " fmt, daoBaseGetTimeStamp(), __FILENAME__, __FUNCTION__, __LINE__, ##__VA_ARGS__); } while(0)
#define	daoDebug(fmt, ...) \
            do { if (daoLogLevel>=DAO_DEBUG) fprintf(stdout, ANSI_COLOR_RESET ANSI_COLOR_BLUE "%s " ANSI_COLOR_RESET ANSI_COLOR_YELLOW "[debug]" ANSI_COLOR_RESET " %s:%s:%d: " fmt, daoBaseGetTimeStamp(), __FILENAME__, __FUNCTION__, __LINE__, ##__VA_ARGS__); } while(0)
#define daoTrace(fmt, ...) \
            do { if (daoLogLevel>=DAO_TRACE) fprintf(stdout, ANSI_COLOR_RESET ANSI_COLOR_BLUE "%s " ANSI_COLOR_RESET "[trace] %s:%s:%d " fmt, daoBaseGetTimeStamp(), __FILENAME__, __FUNCTION__, __LINE__, ##__VA_ARGS__); } while (0)


#ifdef __cplusplus
extern "C"
{
    #endif

    // comment this line if data should not be packed
    // packing data should be use with extreme care, so it is recommended to disable this feature
    //#define DATA_PACKED	

    #define SHAREDMEMDIR        ""        /**< location of file mapped semaphores */

    #define SEMAPHORE_MAXVAL    1 	          /**< maximum value for each of the semaphore, mitigates warm-up time when processes catch up with data that has accumulated */
    #define IMAGE_NB_SEMAPHORE  16            /**< Number of semaphores per image (one per reader) */
    #define DAO_SEM_AUTO        (-1)          /**< semNb: this handle's own semaphore, one no other reader waits on */
    #define CIRCULAR_BUFFER_SIZE 1000         /**< Number of data in the cuircular buffer */

    #define DAO_MAX_COMBINE_CHANNELS 1024     /**< Maximum number of channels that can be combined by daoShmCombineShm2Shm */

    // Data types are defined as machine-independent types for portability

    #define _DATATYPE_UINT8                                1  /**< uint8_t       = char */
    #define SIZEOF_DATATYPE_UINT8	                       1

    #define _DATATYPE_INT8                                 2  /**< int8_t   */
    #define SIZEOF_DATATYPE_INT8	                       1

    #define _DATATYPE_UINT16                               3  /**< uint16_t      usually = unsigned short int */
    #define SIZEOF_DATATYPE_UINT16	                       2

    #define _DATATYPE_INT16                                4  /**< int16_t       usually = short int          */
    #define SIZEOF_DATATYPE_INT16	                       2

    #define _DATATYPE_UINT32                               5  /**< uint32_t      usually = unsigned int       */
    #define SIZEOF_DATATYPE_UINT32	                       4

    #define _DATATYPE_INT32                                6  /**< int32_t       usually = int                */
    #define SIZEOF_DATATYPE_INT32	                       4

    #define _DATATYPE_UINT64                               7  /**< uint64_t      usually = unsigned long      */
    #define SIZEOF_DATATYPE_UINT64	                       8

    #define _DATATYPE_INT64                                8  /**< int64_t       usually = long               */
    #define SIZEOF_DATATYPE_INT64	                       8

    #define _DATATYPE_FLOAT                                9  /**< IEEE 754 single-precision binary floating-point format: binary32 */
    #define SIZEOF_DATATYPE_FLOAT	                       4

    #define _DATATYPE_DOUBLE                              10 /**< IEEE 754 double-precision binary floating-point format: binary64 */
    #define SIZEOF_DATATYPE_DOUBLE	                       8

    #define _DATATYPE_COMPLEX_FLOAT                       11  /**< complex_float  */
    #define SIZEOF_DATATYPE_COMPLEX_FLOAT	               8

    #define _DATATYPE_COMPLEX_DOUBLE                      12  /**< complex double */
    #define SIZEOF_DATATYPE_COMPLEX_DOUBLE	              16

    #define Dtype                                          9   /**< default data type for floating point */
    #define CDtype                                        11   /**< default data type for complex */

    /** @brief  Keyword
     * The IMAGE_KEYWORD structure includes :
     * 	- name
     * 	- type
     * 	- value
     */
    typedef struct {
        char name[16];         /**< keyword name                                                   */
        char type;             /**< N: unused, L: long, D: double, S: 16-char string               */

        union {
            int64_t numl;
            double  numf;
            char    valstr[16];
        } value;

        char comment[80];
        #ifdef DATA_PACKED
    } __attribute__((__packed__)) IMAGE_KEYWORD;
    #else
    } IMAGE_KEYWORD;
    #endif

    /** @brief structure holding two 8-byte integers
     *
     * Used in an union with struct timespec to ensure fixed 16 byte length
     */
    typedef struct {
        int64_t firstlong;
        int64_t secondlong;
    } TIMESPECFIXED;

    typedef struct {
        float re;
        float im;
    } complex_float;

    typedef struct {
        double re;
        double im;
    } complex_double;

    /** @brief Image metadata
     *
     * This structure has a fixed size regardless of implementation when packed
     * @note size = 171 byte = 1368 bit when packed
     *
     *
     *
     */
    typedef struct {
        uint32_t magic;                /**< DAO_SHM_MAGIC                                           */
        uint32_t layout;               /**< DAO_SHM_LAYOUT_VERSION                                  */

        /** @brief Image Name */
        char name[DAO_SHM_NAME_LEN];

        // mem offset = 264 when packed

        /** @brief Number of axis
         *
         * @warning 1, 2 or 3. Values above 3 not allowed.
         */
        uint8_t naxis;

        // mem offset = 81 when packed

        /** @brief Image size along each axis
         *
         *  If naxis = 1 (1D image), size[1] and size[2] are irrelevant
         */
        uint32_t size[3];

        // mem offset = 93 when packed

        /** @brief Number of elements in image
         *
         * This is computed upon image creation
         */
        uint64_t nelement;

        // mem offset = 101 when packed

        /** @brief Data type
         *
         * Encoded according to data type defines.
         *  -  1: uint8_t
         * 	-  2: int8_t
         * 	-  3: uint16_t
         * 	-  4: int16_t
         * 	-  5: uint32_t
         * 	-  6: int32_t
         * 	-  7: uint64_t
         * 	-  8: int64_t
         * 	-  9: IEEE 754 single-precision binary floating-point format: binary32
         *  - 10: IEEE 754 double-precision binary floating-point format: binary64
         *  - 11: complex_float
         *  - 12: complex double
         *
         */
        uint8_t atype;

        // mem offset = 102 when packed

        double creation_time;           /**< creation time (since process start)                                          */
        double last_access;             /**< last time the image was accessed  (since process start)                      */

        // mem offset = 118 when packed

        /** @brief Acquisition time (beginning of exposure
         *
         * atime is defined as a union to ensure fixed 16-byte length regardless of struct timespec implementation
         *
         * Data Type: struct timespec
         * The struct timespec structure represents an elapsed time. It is declared in time.h and has the following members:
         *    time_t tv_sec
         * This represents the number of whole seconds of elapsed time.
         *    long int tv_nsec
         * This is the rest of the elapsed time (a fraction of a second), represented as the number of nanoseconds. It is always less than one billion.
         *
         * On (most ?) 64-bit systems:
         * sizeof(struct timespec) = 16 :  sizeof(long int) = 8;  sizeof(time_t) = 8
         *
         * @warning sizeof(struct timespec) is implementation-specific, and could be smaller that 16 byte. Users may need to create and manage their own timespec implementation if data needs to be portable across machines.
         */
        union {
            struct timespec ts;
            TIMESPECFIXED tsfixed;
        } atime;

        // mem offset = 134 when packed


        uint8_t shared;                 /**< 1 if in shared memory                                                        */
        uint8_t status;              	/**< 1 to log image (default); 0 : do not log: 2 : stop log (then goes back to 2) */

        // mem offset = 136 when packed

        uint8_t logflag;                    /**< set to 1 to start logging         */
        uint16_t sem;
        /**< number of semaphores in use, specified at image creation      */

   // mem offset = 139 when packed

    uint64_t: 0; // align array to 8-byte boundary for speed  -> pushed mem offset to 144 when packed

        uint64_t cnt0;               	/**< counter (incremented if image is updated)                                    */
        uint64_t cnt1;               	/**< in 3D rolling buffer image, this is the last slice written                   */
        uint64_t cnt2;                  /**< in event mode, this is the # of events                                       */

        uint8_t  write;               	/**< 1 if image is being written                                                  */

        uint16_t NBkw;                  /**< number of keywords (max: 65536)                                              */

        // total size is 171 byte = 1368 bit when packed

        uint32_t lastPos;              /**< the 1st positon of the last write                                           */
        uint32_t lastNb;               /**< the number of last write                                                    */
        // total size is 179 bytes = 1432 bit when packed

        uint32_t packetNb;
        uint32_t packetTotal;
        // total size is 187 bytes = 1496 bit when packed
        uint64_t lastNbArray[DAO_PART_MAX];   /**< frame number of each packet (daoShmSetDataPart)      */
        // total size is 1211 bytes = 9688 bit when packed
        #ifdef __APPLE__
        atomic_uint semCounter[IMAGE_NB_SEMAPHORE];
        atomic_uint semLogCounter;
        #endif

        // FIFO members
        uint32_t fifo_size;
        uint32_t fifo_last_written;

        // GPU payload (daoShmCreateGpu), meaningful in md[0] only. Valid when
        // gpu_magic == DAO_GPU_MAGIC; for CPU SHMs (zero-filled at creation)
        // the payload is the data region of this file. For a GPU SHM that
        // region is a host copy, kept up to date if gpu_flags has DAO_GPU_MIRROR.
        uint32_t gpu_magic;
        int32_t  gpu_device;            /**< CUDA ordinal in the creating process (informative)        */
        uint8_t  gpu_uuid[16];          /**< GPU UUID; ordinals depend on CUDA_VISIBLE_DEVICES          */
        uint32_t gpu_flags;             /**< DAO_GPU_MIRROR, ...                                        */
        uint64_t gpu_size;              /**< bytes allocated on the GPU (rounded to its granularity)    */
        uint64_t gpu_id;                /**< unique id of the allocation, matched against daoGpuShmd    */

        // Packet table (daoShmSetPartLayout), meaningful in md[0] only: where
        // each packet of a frame written in parts is. Packet id covers the
        // elements [partStart[id], partStart[id+1]) of the frame. partCount = 0:
        // no table (packets announced at their first write, positions unknown).
        uint32_t partCount;             /**< packets described: ids 0 .. partCount-1            */
        uint32_t partStart[DAO_PART_MAX + 1];   /**< element offset of each packet in the frame  */

        #ifdef DATA_PACKED
    } __attribute__((__packed__)) IMAGE_METADATA;
    #else
    } IMAGE_METADATA;
    #endif

    /** @brief IMAGE structure
     * The IMAGE structure includes :
     *   - an array of IMAGE_KEWORD structures
     *   - an array of IMAGE_METADATA structures (usually only 1 element)
     *
     * @note size = 136 byte = 1088 bit
     *
     */
    typedef struct          		/**< structure used to store data arrays                      */
    {
        char name[DAO_SHM_NAME_LEN]; 	/**< local name (can be different from name in shared memory) */
        // mem offset = 256

        /** @brief Image usage flag
         *
         * 1 if image is used, 0 otherwise. \n
         * This flag is used when an array of IMAGE type is held in memory as a way to store multiple images. \n
         * When an image is freed, the corresponding memory (in array) is freed and this flag set to zero. \n
         * The active images can be listed by looking for IMAGE[i].used==1 entries.\n
         *
         */
        uint8_t used;
        // mem offset = 81

        #ifdef _WIN32
        HANDLE shmfd;						/**< shared memory file handle */
        // mem offset = 89
        #else
        int32_t shmfd;		     	        /**< if shared memory, file descriptor */
        // mem offset = 85
        #endif

        uint64_t memsize; 			        /**< total size in memory if shared    */
        // mem offset = 93

        #ifdef _WIN32
        HANDLE semlog;						/**< pointer to semaphore for logging  (8 bytes on 64-bit system) */
        // mem offset = 101
        #else
        sem_t* semlog; 				        /**< pointer to semaphore for logging  (8 bytes on 64-bit system) */
        // mem offset = 101
        #endif

        IMAGE_METADATA* md;
        // mem offset = 109


    uint64_t: 0; // align array to 8-byte boundary for speed
        // mem offset pushed to 112

        /** @brief data storage array
         *
         * The array is declared as a union, so that multiple data types can be supported \n
         *
         * For 2D image with pixel indices ii (x-axis) and jj (y-axis), the pixel values are stored as array.<TYPE>[ jj * md[0].size[0] + ii ] \n
         * image md[0].size[0] is x-axis size, md[0].size[1] is y-axis size
         *
         * For 3D image with pixel indices ii (x-axis), jj (y-axis) and kk (z-axis), the pixel values are stored as array.<TYPE>[ kk * md[0].size[1] * md[0].size[0] + jj * md[0].size[0] + ii ] \n
         * image md[0].size[0] is x-axis size, md[0].size[1] is y-axis size, md[0].size[2] is z-axis size
         *
         * @note Up to this point, all members of the structure have a fixed memory offset to the start point
         */
        union {
            uint8_t* UI8;  // char
            int8_t* SI8;

            uint16_t* UI16; // unsigned short
            int16_t* SI16;

            uint32_t* UI32;
            int32_t* SI32;   // int

            uint64_t* UI64;
            int64_t* SI64; // long

            float* F;
            double* D;

            complex_float* CF;
            complex_double* CD;

            void* V; // add so the cpp interface and reinterpret cast using templaces to required type.
        } array;                 	/**< pointer to data array */
        // mem offset 120

        #ifdef _WIN32
        HANDLE* semptr;                    /**< array of pointers to semaphores   (each 8 bytes on 64-bit system) */
        // mem offset 128
        #else
        sem_t** semptr;	                    /**< array of pointers to semaphores   (each 8 bytes on 64-bit system) */
        // mem offset 128
        #endif

        IMAGE_KEYWORD* kw;
        // mem offset 136    

        // Semaphores this handle waits on (libdao's own bookkeeping, process memory; NULL
        // until the first wait): [s] is this process's PID once the handle holds semaphore s
        // (-PID: waits on it without holding it, another reader had it). On macOS the
        // array is followed by the lock file of each semaphore (+1, 0: none).
        #ifdef _WIN32
        DWORD* semReadPID;
        #else
        pid_t* semReadPID;
        #endif

        // PID of the process writing the data
        #ifdef _WIN32
        DWORD* semWritePID;
        #else
        pid_t* semWritePID;
        #endif

        #ifdef _WIN32
        HANDLE shmfm;						/**< shared memory file mapping view handle */
        #endif

        // New FIFO members
        uint32_t fifo_last_read;
        uint64_t fifo_last_read_cnt0;

        // GPU SHM (daoShmCreateGpu / daoShmOpen of a GPU SHM), NULL otherwise
        void* d_array;                      /**< device pointer to the payload, valid in this process */
        void* gpu;                          /**< private state of daoGpu.c                             */

        // total size is 152 byte = 1216 bit
        // (on Windows,  160 byte = 1280 bit)
        #ifdef DATA_PACKED
    } __attribute__((__packed__)) IMAGE;
    #else
    } IMAGE;
    #endif

    /** @brief What an SHM file holds, read from its header without opening it
     *
     * Filled by daoShmInfo: no mapping, no semaphore, no GPU attach, nothing
     * written. For a list of SHMs (a viewer, daoShmNetd's catalogue): shape,
     * type, counters of the newest frame. Fixed-size fields, the same on every
     * system.
     */
    typedef struct {
        char     name[DAO_SHM_NAME_LEN]; /**< the name in the header                       */
        uint8_t  naxis;                  /**< 1, 2 or 3                                    */
        uint8_t  atype;                  /**< _DATATYPE_*                                  */
        uint8_t  write;                  /**< the newest frame is being written            */
        uint8_t  gpu;                    /**< 1: the payload is on a GPU (daoShmCreateGpu) */
        uint32_t size[3];                /**< unused axes: 0                               */
        uint64_t nelement;
        uint32_t fifo_size;              /**< 1: not a FIFO                                */
        uint32_t fifo_last_written;      /**< the newest frame                             */
        uint64_t cnt0;                   /**< counters of the newest frame                 */
        uint64_t cnt1;
        uint64_t cnt2;                   /**< frame ID                                     */
        int64_t  atime_ns;               /**< its write time, ns since the epoch (0: none) */
        double   creation_time;
        uint16_t nsem;                   /**< semaphores                                   */
        uint16_t nbkw;                   /**< keywords                                     */
        uint32_t layout;                 /**< DAO_SHM_LAYOUT_VERSION                       */
        uint32_t gpu_flags;              /**< DAO_GPU_MIRROR: host copy kept current       */
        int32_t  gpu_device;
        uint64_t gpu_size;               /**< payload bytes on the GPU                     */
        uint64_t file_size;              /**< bytes of the file                            */
        uint32_t part_count;             /**< packets in its packet table (0: none)        */
    } DAO_SHM_INFO;

    #ifdef __cplusplus
} //extern "C"
#endif


// Function declaration
#ifdef __cplusplus
extern "C" {
    #endif

    DLL_EXPORT void daoSetLogLevel(int logLevel);
    DLL_EXPORT int daoGetLogLevel();
    DLL_EXPORT unsigned daoBaseIp2Int(const char* ip);

    // ----------------------------------------------------------------------
    // Primary SHM API. New code should use these.
    // ----------------------------------------------------------------------

    // creation
    DLL_EXPORT int_fast8_t daoShmCreate(IMAGE* image, const char* name, long naxis, uint32_t* size,
        uint8_t atype, int shared, int NBkw);
    DLL_EXPORT int_fast8_t daoShmCreateFifo(IMAGE* image, const char* name, long naxis, uint32_t* size,
        uint8_t atype, int shared, int NBkw, uint32_t fifo_size);
    DLL_EXPORT int_fast8_t daoShmCreate1D(const char* name, uint32_t nbVal, IMAGE** image);
    DLL_EXPORT int_fast8_t daoShmCreateSem(IMAGE* image, long NBsem);

    // open / close
    DLL_EXPORT int_fast8_t daoShmOpen(const char* name, IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmClose(IMAGE* image);
    // what an SHM file holds, without opening it (lists, catalogues)
    DLL_EXPORT int_fast8_t daoShmInfo(const char* name, DAO_SHM_INFO* info);
    // follow a SHM recreated by a restart (readers, e.g. GUIs; never called by dao itself)
    DLL_EXPORT int daoShmIsStale(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmReattach(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmReattachKeep(IMAGE* image, IMAGE* old);
    DLL_EXPORT int daoShmAutoReattachDefault(void);
    DLL_EXPORT int daoShmFollow(IMAGE* image, double* next_check);

    // write
    DLL_EXPORT int_fast8_t daoShmSetData(IMAGE* image, void* im, uint32_t nbVal);
    DLL_EXPORT int_fast8_t daoShmSetDataQuiet(IMAGE* image, void* im, uint32_t nbVal);
    DLL_EXPORT int_fast8_t daoShmSetDataPart(IMAGE* image, char* im, uint32_t nbVal, uint32_t position,
        uint16_t packetId, uint16_t packetTotal, uint64_t frameNumber);
    DLL_EXPORT int_fast8_t daoShmSetDataPartFinalize(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmSetDataPartFinalizeAt(IMAGE* image, int64_t ns);
    // partial read: wait for / check one packet of a frame being written
    // spin_ns: 0 sleep at once (futex on Linux), -1 spin only, N spin N ns then sleep
    DLL_EXPORT int_fast8_t daoShmWaitPart(IMAGE* image, uint64_t frameNumber, uint16_t packetId,
        const struct timespec* timeout, int64_t spin_ns, void** segment_ptr);
    DLL_EXPORT int_fast8_t daoShmCheckPart(IMAGE* image, uint64_t frameNumber, uint16_t packetId,
        void** segment_ptr);
    // writer computing in place: the frame being written, then announce each packet
    DLL_EXPORT void* daoShmWriteFrame(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmAnnouncePart(IMAGE* image, uint16_t packetId, uint64_t frameNumber);
    // packet table: where each packet is (writer sets it, readers get the range)
    DLL_EXPORT int_fast8_t daoShmSetPartLayout(IMAGE* image, const uint32_t* start, uint32_t nPackets);
    DLL_EXPORT int_fast8_t daoShmSetPartLayoutUniform(IMAGE* image, uint32_t nPackets, uint32_t firstId);
    DLL_EXPORT int_fast8_t daoShmGetPartRange(IMAGE* image, uint16_t packetId, uint32_t* position,
        uint32_t* nbVal);
    DLL_EXPORT int_fast8_t daoShmWaitPartRange(IMAGE* image, uint64_t frameNumber, uint16_t packetId,
        const struct timespec* timeout, int64_t spin_ns, void** segment_ptr, uint32_t* position,
        uint32_t* nbVal);
    DLL_EXPORT int_fast8_t daoShmCombine(IMAGE** imageCube, IMAGE* image, int nbChannel, int nbVal);

    // read
    DLL_EXPORT int_fast8_t daoShmGetData(IMAGE* image, void** segment_ptr, uint32_t* segment_idx, uint64_t* segment_cnt0);
    DLL_EXPORT int_fast8_t daoShmGetDataNext(IMAGE* image, void** segment_ptr, uint32_t* segment_idx, uint64_t* segment_cnt0);
    DLL_EXPORT int_fast8_t daoShmGetDataAt(IMAGE* image, void** segment_ptr, uint_fast32_t fifo_idx);
    DLL_EXPORT int_fast8_t daoShmCheckOverwrite(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmResetReadTail(IMAGE* image, uint32_t* segment_idx, uint64_t* segment_cnt0);
    DLL_EXPORT uint64_t    daoShmGetCounter(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmTimestampShm(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmTimestampShmAt(IMAGE* image, int64_t ns);

    // wait / synchronize
    // daoShmWait waits for the next frame on a semaphore of the SHM no other reader
    // waits on: libdao picks it at the first wait and keeps it for this handle (open)
    // until daoShmClose or the process ends. semNb DAO_SEM_AUTO in the calls below does
    // the same; an explicit semNb is still honoured (with a warning if another reader
    // already waits on it). One handle per waiting thread.
    DLL_EXPORT int_fast8_t daoShmWait(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmWaitTimeout(IMAGE* image, const struct timespec* timeout);
    DLL_EXPORT int32_t     daoShmClaimSem(IMAGE* image);                 /**< this handle's semaphore, or -1 */
    DLL_EXPORT int_fast8_t daoShmSemInUse(IMAGE* image, int32_t semNb);  /**< 1: a reader waits on it, 0: free, -1: error */
    DLL_EXPORT int_fast8_t daoShmReleaseSem(IMAGE* image);               /**< give them back (daoShmClose does it) */
    DLL_EXPORT int_fast8_t daoShmWaitSem(IMAGE* image, int32_t semNb);
    DLL_EXPORT int_fast8_t daoShmWaitSemTimeout(IMAGE* image, int32_t semNb, const struct timespec* timeout);
    DLL_EXPORT int_fast8_t daoShmWaitCounter(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmWaitTargetCounter(IMAGE* image, uint64_t targetCnt0);
    DLL_EXPORT int_fast8_t daoShmWaitData(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmPostSem(IMAGE* image, int32_t semNb);
    DLL_EXPORT int_fast8_t daoShmPostSemAll(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmPostLog(IMAGE* image);

    // ----------------------------------------------------------------------
    // GPU SHM: metadata and semaphores in the /tmp file, payload on a GPU.
    // The GPU payload is held by the daoGpuShmd daemon (started on demand), so
    // it outlives the process that created it, including a crash; it is
    // freed when the /tmp file is removed. daoShmOpen, daoShmSetData,
    // daoShmGetData and daoShmClose handle GPU SHMs transparently; image->d_array
    // is the device pointer for CUDA code. Streams are cudaStream_t / CUstream
    // passed as void* (NULL = default stream). Linux + CUDA only.
    // ----------------------------------------------------------------------
    #define DAO_GPU_MAGIC   0x55504744u   /**< 'DGPU' in md[0].gpu_magic                  */
    #define DAO_GPU_MIRROR  0x1u          /**< keep the /tmp host copy current on each update */

    DLL_EXPORT int         daoShmGpuAvailable(void);
    DLL_EXPORT int_fast8_t daoShmCreateGpu(IMAGE* image, const char* name, long naxis, uint32_t* size,
        uint8_t atype, int device, int NBkw, uint32_t flags);
    DLL_EXPORT int         daoShmIsGpu(const IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmBeginWrite(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmCommit(IMAGE* image, void* stream);
    DLL_EXPORT int_fast8_t daoShmCommitSync(IMAGE* image, void* stream);
    DLL_EXPORT int_fast8_t daoShmSetDataDevice(IMAGE* image, const void* d_src, uint32_t nbVal, void* stream);
    DLL_EXPORT int_fast8_t daoShmCopyToHost(IMAGE* image, void* dst, uint32_t nbVal);

    // ----------------------------------------------------------------------
    // Legacy names, kept for existing code. Each one forwards to the
    // primary-API function it maps to (see comment above each):
    //   daoShmImageCreate            -> daoShmCreate
    //   daoShmImageCreate_FIFO       -> daoShmCreateFifo
    //   daoShmInit1D                 -> daoShmCreate1D
    //   daoShmImageCreateSem         -> daoShmCreateSem
    //   daoShmShm2Img                -> daoShmOpen
    //   daoShmCloseShm               -> daoShmClose
    //   daoShmImage2Shm              -> daoShmSetData
    //   daoShmImage2ShmQuiet         -> daoShmSetDataQuiet
    //   daoShmImagePart2Shm          -> daoShmSetDataPart
    //   daoShmImagePart2ShmFinalize  -> daoShmSetDataPartFinalize
    //   daoShmCombineShm2Shm         -> daoShmCombine
    //   daoShmGetNewestSegment       -> daoShmGetData
    //   daoShmGetNextSegment         -> daoShmGetDataNext
    //   daoShmGetArbitrarySegment    -> daoShmGetDataAt
    //   daoShmCheckSegmentOverwrite  -> daoShmCheckOverwrite
    //   daoShmResetTail              -> daoShmResetReadTail
    //   daoShmWaitForSemaphore       -> daoShmWaitSem
    //   daoShmWaitForSemaphoreTimeout-> daoShmWaitSemTimeout
    //   daoShmWaitForCounter         -> daoShmWaitCounter
    //   daoShmWaitForTargetCounter   -> daoShmWaitTargetCounter
    //   daoShmWaitForNextSegment     -> daoShmWaitData
    //   daoSemPost                   -> daoShmPostSem
    //   daoSemPostAll                -> daoShmPostSemAll
    //   daoSemLogPost                -> daoShmPostLog
    // ----------------------------------------------------------------------

    DLL_EXPORT int_fast8_t daoShmInit1D(const char* name, uint32_t nbVal, IMAGE** image);
    DLL_EXPORT int_fast8_t daoShmShm2Img(const char* name, IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmImage2Shm(void* im, uint32_t nbVal, IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmImage2ShmQuiet(void* im, uint32_t nbVal, IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmImagePart2Shm(char* im, uint32_t nbVal, IMAGE* image, uint32_t position,
        uint16_t packetId, uint16_t packetTotal, uint64_t frameNumber);
    DLL_EXPORT int_fast8_t daoShmImagePart2ShmFinalize(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmImageCreateSem(IMAGE* image, long NBsem);
    DLL_EXPORT int_fast8_t daoShmImageCreate_FIFO(IMAGE* image, const char* name, long naxis, uint32_t* size,
        uint8_t atype, int shared, int NBkw, uint32_t fifo_size);
    DLL_EXPORT int_fast8_t daoShmImageCreate(IMAGE* image, const char* name, long naxis, uint32_t* size,
        uint8_t atype, int shared, int NBkw);

    DLL_EXPORT int_fast8_t daoShmCombineShm2Shm(IMAGE** imageCude, IMAGE* image, int nbChannel, int nbVal);
    DLL_EXPORT int_fast8_t daoShmWaitForSemaphore(IMAGE* image, int32_t semNb);
    DLL_EXPORT int_fast8_t daoShmWaitForSemaphoreTimeout(IMAGE* image, int32_t semNb, const struct timespec* timeout);
    DLL_EXPORT int_fast8_t daoShmWaitForCounter(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmWaitForTargetCounter(IMAGE* image, uint64_t targetCnt0);

    DLL_EXPORT int_fast8_t daoShmGetNextSegment(IMAGE* image, void** segment_ptr, uint32_t* segment_idx, uint64_t* segment_cnt0);
    DLL_EXPORT int_fast8_t daoShmWaitForNextSegment(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmGetArbitrarySegment(IMAGE* image, void** segment_ptr, uint_fast32_t fifo_idx);
    DLL_EXPORT int_fast8_t daoShmGetNewestSegment(IMAGE* image, void** segment_ptr, uint32_t* segment_idx, uint64_t* segment_cnt0);
    DLL_EXPORT int_fast8_t daoShmCheckSegmentOverwrite(IMAGE* image);
    DLL_EXPORT int_fast8_t daoShmResetTail(IMAGE* image, uint32_t* segment_idx, uint64_t* segment_cnt0);

    DLL_EXPORT int_fast8_t daoShmCloseShm(IMAGE* image);

    DLL_EXPORT int_fast8_t daoSemPost(IMAGE* image, int32_t semNb);
    DLL_EXPORT int_fast8_t daoSemPostAll(IMAGE* image);
    DLL_EXPORT int_fast8_t daoSemLogPost(IMAGE* image);

    #ifdef __cplusplus
}
#endif

#endif
