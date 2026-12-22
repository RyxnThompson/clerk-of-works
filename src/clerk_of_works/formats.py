"""The binary file formats the clerk knows, by how a file starts.

A known format is not a safe one: it means only that the line checks have nothing to
read in it. The secret scan reads every binary file, known or not.
"""

from __future__ import annotations

import re

# Enough of a file to recognise any format below (a tar names itself at byte 257).
START = 512

# Short markers are matched with the fixed bytes around them: "BM" or "MZ" alone
# starts plenty of files that are no bitmap and no program.
_FORMATS = {
    "image": (
        rb"\x89PNG\r\n\x1a\n", rb"\xff\xd8\xff", rb"GIF8[79]a", rb"BM.{4}\0{4}", rb"8BPS\0",
        rb"\0\0[\x01\x02]\0[^\0]\0", rb"icns", rb"II\*\0", rb"MM\0\*", rb"RIFF.{4}WEBP",
        rb"\0\0\0\x0c(?:JXL |jP  )\r\n\x87\n",
    ),
    "font": (
        rb"\0\x01\0\0\0[^\0]", rb"true\0", rb"OTTO\0", rb"ttcf\0", rb"wOF[F2]",
        rb"\x80\x01.{4}%!", rb".{8}[\0\x01\x02]\0[\x01\x02]\0.{22}LP",
    ),
    "document": (rb"%PDF-",),
    "archive": (
        rb"PK(?:\x03\x04|\x05\x06|\x07\x08)", rb"\x1f\x8b\x08", rb"BZh[1-9](?:1AY&SY|\x17rE8P\x90)",
        rb"\xfd7zXZ\0", rb"7z\xbc\xaf\x27\x1c", rb"Rar!\x1a\x07", rb"\x28\xb5\x2f\xfd",
        rb"\x04\x22\x4d\x18", rb".{257}ustar",
    ),
    "program or library": (
        rb"\x7fELF", rb"MZ.{60}\0\0", rb"\xfe\xed\xfa[\xce\xcf]", rb"[\xce\xcf]\xfa\xed\xfe",
        rb"\xca\xfe\xba\xbe", rb"\0asm", rb"!<arch>\n",
    ),
    "database": (rb"SQLite format 3\0",),
    "audio or video": (
        rb"ID3[\x02-\x04]", rb"\xff[\xf2\xf3\xfa\xfb][^\xf0-\xff]", rb"OggS\0", rb"fLaC",
        rb"MThd\0\0\0\x06", rb"RIFF.{4}(?:WAVE|AVI )", rb"FORM.{4}AIF[FC]", rb"FLV\x01",
        rb"\0\0..ftyp", rb"\x1aE\xdf\xa3", rb"\0\0\x01[\xb3\xba]",
        rb"\x30\x26\xb2\x75\x8e\x66\xcf\x11",
    ),
}  # fmt: skip
_KNOWN = re.compile(b"|".join(p for group in _FORMATS.values() for p in group), re.DOTALL)

# Names that a program runs or reads as source. `GIF89a=1;` is a valid first line of a
# JavaScript file, so under such a name a signature proves nothing. `.pth` is left out:
# a PyTorch model is a real ZIP under that name.
_CODE = re.compile(
    r"""
    .*\.(?:
        [cm]?[jt]sx? | es6? | js[em] | gs | vue | svelte | astro | coffee
      | py[wixz]? | pyzw | rb | rake | gemspec | php[3-8s]? | pht | phtml | phar | inc | module
      | p[lmp] | t | lua | tcl | r | rmd | jl | cr | raku | gd | el | lisp | scm | rkt
      | (?:ba|z|fi|k|c|tc|w)?sh | bats | nu | f?cgi | command | ps1 | ps[md]1 | bat | cmd
      | vb[se]? | wsf | hta | awk | sed | applescript | ahk | au3 | nsi
      | java | kts? | groovy | gradle | scala | sbt | clj[cs]? | go | rs | swift | dart
      | [ch] | cc | [ch]pp | [ch]xx | hh | inl | mm? | csx? | fsx? | exs? | [eh]rl | hs
      | mli? | nim | zig | d | pas | f90 | asm | s | sol | v | vhd | sql | graphql | proto
      | tf | tfvars | hcl | nix | bzl | cmake | mk | make | dockerfile
      | x?html | htm | svg | xml | xslt? | xaml | s?css | sass | less | styl | mdx
      | as[pcmh]x? | asax | jsp[xf]? | cf[mc] | [rv]b?html | cshtml | razor
      | njk | ejs | erb | hbs | haml | slim | pug | mustache | liquid | twig | jinja2? | j2
      | tpl | tmpl | json[5c]? | ya?ml | toml | ini | cfg | conf | config | env | properties
      | ipynb | [a-z]+proj | props | targets | sln | plist | service | desktop | reg | inf
      | htaccess
    )
    | (?:gnu)?makefile | (?:docker|container|jenkins)file(?:\..*)?
    | (?:vagrant|rake|gem|proc|just|brew|pod|fast|tilt|snake|earth)file
    | gradlew | mvnw | configure | cmakelists\.txt | meson\.build | sconstruct | sconscript
    | (?-i:BUILD|WORKSPACE|BUCK|PKGBUILD)  # `build` can be a compiled program
    | pre-(?:commit|merge-commit|push|rebase|receive|applypatch|auto-gc)  # git hooks
    | post-(?:commit|merge|checkout|rewrite|receive|update|applypatch)
    | (?:prepare-)?commit-msg
    | \.[a-z_]+rc | \.(?:bash_|z)?(?:profile|login|logout) | \.zshenv
    """,
    re.VERBOSE | re.IGNORECASE | re.DOTALL,
)


def looks_like_code(path: str) -> bool:
    """True when the file's name ends like code or a script, or is a known script name."""
    return _CODE.fullmatch(path.rsplit("/", 1)[-1]) is not None


def known(path: str, start: bytes) -> bool:
    """True when ``start``, the first bytes of the file at ``path``, is a known binary
    format and nothing says the file is a script all the same."""
    if start.startswith(b"#!") or looks_like_code(path):
        return False
    return _KNOWN.match(start[:START]) is not None
