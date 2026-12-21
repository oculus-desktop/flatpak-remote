#!/bin/sh
# The backend is built into the app, so the launcher uses it instead of downloading one.
export NEXUS_BUNDLED_BACKEND=/app/libexec/nexus-backend
# The GE-Proton a game can be switched to (shared-proton.patch)
export NEXUS_SHARED_PROTON=/app/share/compatibilitytools.d/GE-Proton
# The GPU, which games inherit. The Dock and the Applications menu choose one and say for whom (OCULUS_GPU_APP). Started
# any other way (a link, a file, a terminal) whatever GPU variables are here are left over from the starter: use the
# choice oculus-settings-daemon wrote. A NAME=value line sets a variable, a bare NAME removes it.
gpu_choice=${XDG_CONFIG_HOME:-}/oculus-gpu.env
case ${OCULUS_GPU_APP:-} in
    org.xodusgaming.nexus*|xodus-nexus-*) ;;
    *)
        if [ -r "$gpu_choice" ]; then
            while IFS= read -r line; do
                case $line in
                    *=*) export "${line?}" ;;
                    ?*) unset "$line" ;;
                esac
            done < "$gpu_choice"
        fi
        ;;
esac
exec zypak-wrapper /app/nexus/xodus-nexus "$@"
