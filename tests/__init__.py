"""The suite runs as a person would run `clerk`, in an agent's shell too: the variables
that say an agent started the shell are cleared once, here. Tests of the refusal set one."""

import os

from clerk_of_works.people import MARKERS

for _name in MARKERS:
    os.environ.pop(_name, None)
