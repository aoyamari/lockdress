import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.fixture(params=["tirion-deepseek.sh", "tirion-fix.sh"])
def runner(tmp_path, request):
    root = tmp_path / "test project"
    script = root / "scripts" / request.param
    script.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).resolve().parents[1] / "scripts" / script.name, script)
    config = root / ".config/night-shift/deepseek.env"
    config.parent.mkdir(parents=True)
    config.write_text("DEEPSEEK_API_KEY=dummy\n")
    source = root / "corpus/sample/migration.py"
    source.parent.mkdir(parents=True)
    source.write_text("# original\n")
    prompt = root / "prompt.txt"
    prompt.write_text("test prompt")
    output = source.with_name("tirion_rewrite.py")
    args = ["sample"] if script.name == "tirion-deepseek.sh" else [source, prompt, output]
    bindir = root / "test bin"
    bindir.mkdir()
    env = {"HOME": str(root), "TMPDIR": str(tmp_path), "XDG_CACHE_HOME": str(root / "cache"),
           "PATH": f"{bindir}:/usr/bin:/bin"}
    return script, args, output, bindir, env


@pytest.mark.parametrize("override", [False, True])
def test_tirion_resolution_before_clean_env(runner, override):
    script, args, output, bindir, env = runner
    binary = bindir / ("custom tirion" if override else "tirion")
    if override:
        env["TIRION_BIN"] = str(binary)
        (bindir / "tirion").write_text("#!/bin/bash\nexit 1\n")
        (bindir / "tirion").chmod(0o755)
    binary.write_text('''#!/bin/bash
set -eu
[[ $PATH == /usr/local/bin:/usr/bin:/bin && $DEEPSEEK_API_KEY == dummy ]]
printf '# rewritten\\n' > migration.py
echo '{"type":"run_outcome","data":{"outcome":{"status":"completed"}}}'
''')
    binary.chmod(0o755)
    # Never commit or launch anything other than the fixture, even on regression.
    env["EXPECTED_BIN"] = str(binary)
    harness = '''
git() { [[ ${*: -1} != --quiet ]]; }
env() {
    [[ $1 == -i && $8 == TMPDIR=* && $9 == timeout && ${11} == "$EXPECTED_BIN" ]] || return 99
    command env "$@"
}
source "$0"
'''
    result = subprocess.run(["bash", "-c", harness, script, *args], cwd=bindir.parent,
                            env=env, capture_output=True, text=True, timeout=10)
    assert "run_outcome=completed" in result.stdout, result.stderr
    assert result.returncode == 0
    assert output.read_text() == "# rewritten\n"
