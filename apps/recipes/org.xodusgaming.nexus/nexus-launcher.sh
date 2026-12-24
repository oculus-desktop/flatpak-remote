#!/bin/sh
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
# What desktop, menu and Steam shortcuts run, on the host: the launcher's path inside the sandbox does not exist there.
# The data folder has the same path on both sides.
launch=${XDG_DATA_HOME:-$HOME/.local/share}/nexus-host-launch
printf '#!/bin/sh\nunset XDG_DATA_HOME\nexec flatpak run org.xodusgaming.nexus "$@"\n' > "$launch.new" && chmod 0755 "$launch.new" && mv "$launch.new" "$launch"
exec /app/usr/bin/nexus "$@"
