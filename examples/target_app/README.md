# Target app (publisher test bed)

Three migrations as an application repo would hold them (copies of `corpus/c01`, `c03`, `c05` originals).
`lockdress publish` opens one PR per verified rewrite that replaces a file here, on a deterministic branch
`lockdress/<slug>-<base sha>`; the SonarCloud check-run on the PR head decides whether the Sonar fix lane runs.

These files are analysed by SonarCloud but excluded from coverage: a migration is verified by Lockdress rehearsal
(two-clone verifier + load runs), not by unit tests.
