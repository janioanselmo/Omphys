# Activates the Omphys conda environment (/opt/omphys) without conda: what `conda activate`
# does, i.e. PATH, CONDA_PREFIX and the packages' activate.d scripts. Sourced by bash login
# shells (/etc/profile.d), the command wrappers in /usr/local/bin and the image entrypoint.
if [ -z "${OMPHYS_ENV_ACTIVE:-}" ]; then
    export OMPHYS_ENV_ACTIVE=1
    export CONDA_PREFIX=/opt/omphys
    case ":${PATH}:" in
        *:/opt/omphys/bin:*) ;;
        *) export PATH="/opt/omphys/bin:${PATH}" ;;
    esac
    for _omphys_script in /opt/omphys/etc/conda/activate.d/*.sh; do
        [ -r "$_omphys_script" ] && . "$_omphys_script"
    done
    unset _omphys_script
fi
