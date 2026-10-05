# Example pipelines

Two tiny pipelines (alpine based, a few seconds each) to try OpenPipe with.

| Directory | Provider | Highlights |
| --- | --- | --- |
| `github-actions-demo/` | GitHub Actions (`act`) | 3 jobs chained with `needs` |
| `gitlab-ci-demo/` | GitLab CI (`gitlab-ci-local`) | stages build/test/deploy, `needs`, a failing `allow_failure` job |

They are plain directories; `just example-github`, `just example-gitlab` and `just examples` run them. The compose file
mounts the parent directory of the repository as `/projects`, so inside the container they live at
`/projects/OpenPipe/examples/<name>`.

Both need a git repository to run (act and gitlab-ci-local look at `git`): the recipes copy them to a temporary git
repository first.
