"""Keep open reviews valid when a shared file changes without changing what they judge.

`_PACKED`: an item review refuses a candidate that reads files outside itself, before it draws
anything. What a reviewer judges stays the same, so accepted items keep their target.

`_PREVIEW`: approval previews are made from Blender pictures instead of the game. That changes
nothing a reviewer looks at, so every review keeps the key these exact versions replaced.

`_RESUME`: an interrupted review continues from its finished frames. The frames, checks and
pictures a reviewer judges stay the same, so open reviews keep their key.

`_MESSAGES`: a missing render says what to run again, and a failed capture of vanilla peers deletes
its game. No picture or check changes.

`_SHARED`: keep unrelated review targets unchanged when the pipe check lands.

Seven shared files changed only to connect the check to full fluid reviews.
For other reviews, keep the previous input key (9cb03405) for these exact
versions. Any later edit gets its own key as usual. File and evidence
checks still use the digest of the actual bytes.
"""
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_MESSAGES = {
    "forge/item_review.py": (
        "d5eefa630a661f0f3eb5147d6e8492caafeceab38c870fe8dcffd04634cb983b",
        "67da4592c9eefb8c5a4b857375c31a78e2095529ec9132485915c41989b140e3",
    ),
    "forge/vanilla_peers.py": (
        "789ed2e69b9e5b22e24d1fe373055a2d8c3dac9af46984f2d08485decaba177c",
        "c14d6d868f235027894273bcd5a39e6643cbcecb2f65a29638c3b70d2d94730b",
    ),
}
_PACKED = {
    "forge/item_review.py": (
        "93a90bca2ec11855cc1d3e51281e6ad326748ff3fdce511b1a7871405c77ac06",
        "b397d27bb588cd72ebc65f0a8055c05ff7671046146df085ad8792836c08f8d7",
    ),
}
_PREVIEW = {
    "forge/item_review.py": (
        "b397d27bb588cd72ebc65f0a8055c05ff7671046146df085ad8792836c08f8d7",
        "1c7e5ae884543f49406cbf0b9bd0277d3cee4372e85c8723896dd75379210e69",
    ),
    "forge/promote.py": (
        "e65a9f036f60862dbbaf62d1a1bf6859f9d1c44f599e644054571a5019bb64a3",
        "75944734fa0819fe40feb77348a6f986d8f01e46f5ccad45388afb82fc2124e1",
    ),
    "forge/review_flow.py": (
        "5c6cd1af8e52c73cce8014504191be1f2a120cfd726e359370e1b61b87e26861",
        "0a1264f6cfe5f7eb8af8712d6882881f1b671484f182401a2287f8d14ff7c8be",
    ),
    "forge/review_gate.py": (
        "874f1da1ffc3788e285435c4f06e1f3ef845dc72890fc3d4f20432f2ac53402f",
        "6b30832e8dec778cb2537a216b0ade7e0abfe359bae880b66b0fa3c4415dd6f7",
    ),
    "skills/forge/references/review-gate.md": (
        "fdeb68071e24e95d05875256a289f16b7033ebcfca06eac3390ba9d6ba663147",
        "d0f1a0bacd1f74cf1e9931bcdaca171f5973116b14d26f5640f05cd0cbf260f7",
    ),
}
_RESUME = {
    "forge/review_packet.py": (
        "1c5b3d3dba9db7d59768ef412f7e6d7b609e815c5c53806e702c921694797a28",
        "961bcac37df025ee117a63aeb2344ada9c212b8ee08f00bfb7fe92d76a710f3d",
    ),
}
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


def shared_input(path: Path, current: str, *, fluid: bool = False) -> str:
    if path.is_relative_to(_ROOT):
        name = path.relative_to(_ROOT).as_posix()
        # The pipe check does change what a fluid building's review covers.
        for table in (_MESSAGES, _PACKED, _RESUME, _PREVIEW, *(() if fluid else (_SHARED,))):
            pair = table.get(name)
            if pair and current == pair[0]:
                current = pair[1]
    return current
