"""What the reviewer uses. Constants on main, never read from variables: a person changes them."""

MODEL = "claude-fable-5-2"
EFFORT = "high"
MAX_TOKENS = 32_000  # thinking counts too
CLAUDE = "https://api.anthropic.com/v1/messages"
CLAUDE_VERSION = "2023-06-01"
GITHUB = "https://api.github.com"

BASE = "main"
CHECK = "agent-review"

ANSWER_SECONDS = 600  # for Claude's whole answer, by the clock
CALL_SECONDS = 60  # for each read of any answer
MOST_FILES = 300  # GitHub lists no more than this, and does not say when it stops
MOST_TEXT = 400_000  # characters sent to Claude
MOST_STREAM = 20_000_000  # bytes of Claude's streamed answer
MOST_JSON = 60_000  # characters in the line passed from Review to Post
MOST_POSTED = 50_000  # characters of the model's text in one post
