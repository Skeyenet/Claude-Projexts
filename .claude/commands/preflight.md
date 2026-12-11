---
description: Run every check CI will run, before pushing
---
Run the pre-push checks from CLAUDE.md step 6 and report each as pass or fail with the error text:

```bash
npx -y esbuild@0.25 stillwater.jsx --loader:.jsx=jsx --log-level=error >/dev/null
python3 -m py_compile scripts/*.py
bash -n scripts/*.sh
```

Then check the commits on this branch that are not on origin/main: subject imperative and under 72 characters, body present when more than 50 lines changed, under 400 changed lines per commit, trailers present. If any behaviour changed, confirm CHANGELOG.md has a line under Unreleased. List what fails and fix it before pushing. Do not push to main.
