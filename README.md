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

Note: keyless signing records the image name and workflow identity in the public Sigstore
transparency log. Application source code is not published.
