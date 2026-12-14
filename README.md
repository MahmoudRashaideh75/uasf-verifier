# uasf-verifier

The judge for UASF-built applications. This folder is published as its own public repository,
`MahmoudRashaideh75/uasf-verifier`, so that application repositories in any account can call it
and so that the factory's GitHub token, which only reaches the application repositories,
can never change it.

- `.github/workflows/verify-python.yml`: gates, clean install on a fresh machine, keyless signing
- `trace/`: requirement trace gate
- `frozen/`: frozen-file manifest check
- `scripts/`: the Python behind both

Signatures are made with Sigstore keyless signing. The certificate names this workflow, so the
VPS verifies a release with:

    cosign verify IMAGE@DIGEST \
      --certificate-oidc-issuer https://token.actions.githubusercontent.com \
      --certificate-identity-regexp '^https://github.com/MahmoudRashaideh75/uasf-verifier/\.github/workflows/verify-python\.yml@refs/heads/main$'

Signing runs in its own `publish` job, after every gate has passed. The gate jobs hold only
`contents: read`; only `publish` can push packages or get a signing token, and it runs no
checkout and no application code: it loads the exact image file the `release` job tested
(checked by SHA-256), pushes it, and signs it. With the signature it attaches an SPDX SBOM and a
release record (predicate type `https://github.com/MahmoudRashaideh75/uasf-verifier/release/v1`)
naming the repository, commit, run, frozen-test root, image digest and SBOM hash. The factory
checks that record before a staging deploy:

    cosign verify-attestation IMAGE@DIGEST --type https://github.com/MahmoudRashaideh75/uasf-verifier/release/v1 \
      --certificate-oidc-issuer https://token.actions.githubusercontent.com \
      --certificate-identity-regexp '<same as above>'

Every third-party action is pinned to a full commit SHA. Changes here reach every build the
moment they merge to `main`: merge only while no build is between push and verdict.

Note: keyless signing records the image name and workflow identity in the public Sigstore
transparency log. Application source code is not published.
