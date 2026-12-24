# omp in the profile of the project it starts in, or of the session file it is given (./omp-profile.sh).
# --profile, OMP_PROFILE and PI_PROFILE win, also when empty.

# omp would create a profile it does not know, without a word.
must_exist() {
  local name=${1//[[:space:]]/}
  local profiles=$HOME/${PI_CONFIG_DIR:-.omp}/profiles
  [[ -z $name || $name == default || -d $profiles/$name ]] || {
    echo "omp: there is no profile '$name' in $profiles; new ones are declared in dotfiles, modules/base/ai/profiles.nix" >&2
    exit 1
  }
}

folder=.
session=
flag=
# these have a --profile or arguments of their own
own_options=0
if [[ ${1-} =~ ^(bench|browser-relay|grep)$ ]]; then own_options=1; fi

before=
for arg in "$@"; do
  [[ $arg != -- ]] || break
  case $before in
    --cwd) folder=$arg ;;
    --profile) ((own_options)) || flag=1 profile=$arg ;;
  esac
  before=$arg
  case $arg in
    --cwd=*) folder=${arg#*=} ;;
    --profile=*) ((own_options)) || flag=1 profile=${arg#*=} ;;
  esac
  if [[ $arg == --*=* ]]; then arg=${arg#*=}; fi
  if [[ $arg == *.jsonl && -f $arg ]]; then session=$arg; fi
done

if [[ -n $flag ]]; then
  must_exist "$profile"
elif [[ -v OMP_PROFILE ]]; then
  must_exist "$OMP_PROFILE"
elif [[ -v PI_PROFILE ]]; then
  must_exist "$PI_PROFILE"
elif [[ ! -v PI_CODING_AGENT_DIR ]]; then # a folder chosen for the default profile; a named one would ignore it
  profile=$(@omp-profile@ "${session:-$folder}")
  if [[ -z $session ]]; then export OMP_PROJECT_PROFILE=$profile; fi
  must_exist "$profile"
  if [[ $profile != default ]]; then export OMP_PROFILE=$profile; fi
fi

exec @omp@ "$@"
