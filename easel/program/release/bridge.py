# ---------------------------------------------------------------- the easel program (6.0.0)
# From 6.0.0 easel is one program in ~/.easel/bin, and needs no Python. An older easel updates itself by downloading
# this file. The helper then fetches the program once and hands every command over to it. When the program cannot run,
# as on a Windows computer whose Smart App Control refuses programs with no signature, this helper does the work itself.
# The release tool puts this text into easel.py, before its last block.

def program_path():
    return bin_dir() / ("easel.exe" if os.name == "nt" else "easel")


def program_name():
    """This computer's program in the release, such as easel-darwin-arm64."""
    import platform
    system = "windows" if os.name == "nt" else "darwin" if sys.platform == "darwin" else "linux"
    machine = platform.machine()
    if system == "windows":
        machine = os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or ""
    arm = machine.lower() in ("arm64", "aarch64")
    if system == "darwin" and not arm:      # an Intel Python can run on Apple silicon
        arm = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.strip() == b"1"
    return f"easel-{system}-{'arm64' if arm else 'amd64'}" + (".exe" if system == "windows" else "")


def is_program(p):
    """False for the launcher script that this helper keeps at the same path."""
    try:
        with open(p, "rb") as f:
            return f.read(2) not in (b"#!", b"")
    except OSError:
        return False


def fetch_program():
    """Put this computer's program in place. Raises when it does not arrive whole, or does not run here."""
    def get(name):
        with urllib.request.urlopen(RELEASE + name, timeout=300) as r:
            return r.read()
    name = program_name()
    sums = dict(reversed(line.split()) for line in get("SHA256SUMS").decode("ascii").splitlines() if line.strip())
    data = get(name)
    if hashlib.sha256(data).hexdigest() != sums.get(name):
        raise ValueError("the download does not match its hash")
    bin_dir().mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".update-", suffix=".exe" if os.name == "nt" else "", dir=str(bin_dir()))
    tmp = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        tmp.chmod(0o755)
        out = subprocess.run([str(tmp), "version"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
        if out.decode("ascii", "replace").strip() != VERSION:
            raise ValueError("the program does not run on this computer")
        os.replace(tmp, program_path())
    finally:
        remove_file(tmp)
    # The program writes its skill files. The files that this helper still uses stay until the program runs alone.
    subprocess.run([str(program_path()), "_skill"], env=dict(os.environ, EASEL_BRIDGE="1"), stdout=subprocess.DEVNULL)


def hand_over(args):
    """Run the command with the program. Returns its exit code, or None when this helper must do the work."""
    if not is_installed_copy():
        return None
    tried = STATE / "program-tried"      # the version whose program does not run here: do not download it on each run
    if not is_program(program_path()):
        try:
            if tried.read_text(encoding="utf-8").strip() == VERSION:
                return None
        except OSError:
            pass
        try:
            fetch_program()
        except Exception as e:
            if not isinstance(e, urllib.error.URLError):      # with no answer from the site, the next run tries again
                try:
                    write_text(tried, VERSION + "\n")
                except OSError:
                    pass
            return None
    try:
        p = subprocess.Popen([str(program_path())] + (["_skill"] if args[:1] == ["_launcher"] else args), env=dict(os.environ, EASEL_BRIDGE="1"))
    except OSError:
        return None
    while True:
        try:
            return p.wait()
        except KeyboardInterrupt:
            continue        # the program gets the same Ctrl-C and stops the run


if __name__ == "__main__" and not os.environ.get("EASEL_NO_PROGRAM"):
    import urllib.error
    _code = hand_over(sys.argv[1:])
    if _code is not None:
        sys.exit(_code)
