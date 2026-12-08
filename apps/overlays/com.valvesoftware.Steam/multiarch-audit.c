/* Let Fedora's loader find the libraries of Steam's runtimes without help from ld.so.cache, as freedesktop's loader does.
 *
 * Steam runs in Debian-based containers with our loader. pressure-vessel gives all of them one ld.so.cache, which each
 * new container rewrites with its own libraries. After a game's runtime started, the client could no longer find
 * libraries only its own runtime has (libpcre.so.3), and no game started. freedesktop's loader also searches
 * /lib/<triplet> by itself, so it does not notice; ours searches /lib64 or /lib.
 *
 * Loaded with LD_AUDIT. Only the loader's last step, its default directories, is touched. Outside the containers
 * /lib/<triplet> does not exist and nothing changes.
 */
#define _GNU_SOURCE
#include <limits.h>
#include <link.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#ifndef LIBRARY_DIR
# ifdef __x86_64__
#  define LIBRARY_DIR "/lib/x86_64-linux-gnu"
# else
#  define LIBRARY_DIR "/lib/i386-linux-gnu"
# endif
#endif

unsigned int la_version(unsigned int version) {
    return version < LAV_CURRENT ? version : LAV_CURRENT;
}

/* Called for each place the loader is about to try; the returned path is tried instead. The loader holds its lock. */
char *la_objsearch(const char *name, uintptr_t *cookie, unsigned int flag) {
    static char path[PATH_MAX];
    const char *file = strrchr(name, '/');

    if (flag == LA_SER_DEFAULT && file != NULL
        && (size_t) snprintf(path, sizeof path, "%s%s", LIBRARY_DIR, file) < sizeof path
        && access(path, F_OK) == 0)
        return path;
    return (char *) name;
}
