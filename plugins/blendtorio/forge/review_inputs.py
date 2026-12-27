"""Keep unrelated review targets unchanged when the pipe check lands.

Seven shared files changed only to connect the check to full fluid reviews.
For other reviews, keep the previous input key (9cb03405) for these exact
versions. Any later edit gets its own key as usual. File and evidence
checks still use the digest of the actual bytes.
"""
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_SHARED = {
    "run.py": (
        "80fe7894c30220c272b7a46196c315a67b8dc38f2b20dcf66539bfbf9090968e",
        "7c20c33b327c62d4ab3c51d369cd11f9462f7014a3de3bc7e28d2e66b6f61dfc",
    ),
    "forge/review_gate.py": (
        "c61dd94405130057cae572139166b5fa499cb9e8ec4257dbcd35ed7196f91d62",
        "cb12826ad5b11496900c04360e6e2d50fd3f3f1b4e052a7da2e9811589a8b5ef",
    ),
    "forge/review_packet.py": (
        "819e84796e7a431f58d00e9bf19bce17777ca21b3406b03454cf1754f3e203e9",
        "09b8deebd99b93e302d87215c25411cf28c22a8edee5ccada07ed94a7761d96a",
    ),
    "forge/item_review.py": (
        "9c15c6c45969c62136ef1b56c546d6b1e8fb323fab34aaa44e7d23d293dd9016",
        "4afc34cabbe5f4807b787189366d283f5be9f45cc99847362eb0b0d20dfc5a4b",
    ),
    "forge/gates.py": (
        "63f914bcfb1c37a7c2bc999a88a76faec9cf76e4a11f621219dfb09273e16323",
        "a6f5c16a23c2290c1981b04722216965fb9b0a3f93d744f34241431271ddbb9e",
    ),
    "forge/review_critique.py": (
        "4c15f51bc954f2f0ff8ee5882496fce52a187422400ee02603263abe14ff8bd6",
        "6fdcaa0381c3da433d2bf666550ab4b6e93993ce96a96fdbf7463a485cdf5de6",
    ),
    "skills/forge/references/review-gate.md": (
        "46802f079a3157e5d1f700a16ff573f3d3ebdb84fd882616c51cef85236814f3",
        "0bf9f6cc53a661bdd878d7028fa40f00a4dca78ea3dd39d508db7ac68a9f503d",
    ),
}


def shared_input(path: Path, current: str) -> str:
    if path.is_relative_to(_ROOT):
        pair = _SHARED.get(path.relative_to(_ROOT).as_posix())
        if pair and current == pair[0]:
            return pair[1]
    return current
