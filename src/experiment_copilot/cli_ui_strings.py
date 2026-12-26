"""The local screen's own wording (docs/IMPLEMENTATION_PLAN.md §4.5, D-41, D-51), in the
EXPCOPILOT_LANG language; app.js asks for it. Split from cli_ui.py when it passed 400
lines (§2.3).
"""

# The demo screen's own wording (demo/build.py, D-78); demo/demo.js has DEMO_REFUSAL too.
DEMO_TITLE = "Experiment Copilot demo"
DEMO_FOOT = "Demo with example data"
DEMO_BANNER = (
    "Demo: example experiments computed in advance by this tool's code. Design conversations, "
    "analysis and computing again work once the tool is installed on your computer."
)
DEMO_REFUSAL = "This does not work in the demo. Install the tool on your computer to use it."
DEMO_RECOMPUTE = (
    "The demo cannot compute again on other conditions. Install the tool on your computer to "
    "try it."
)

STRINGS = (
    "Experiments",
    "New experiment",
    "Open on 127.0.0.1 only",
    "Today",
    "Yesterday",
    "Previous 7 days",
    "Older",
    "No experiments yet.",
    "Could not read this spec.",
    "What would you like to test?",
    "Describe the change and the effect you expect",
    "You can start without knowing the numbers",
    "Will calling studios that have not opened a class ten days after joining the platform raise "
    "openings?",
    "Will a new signup button design raise signups?",
    "Numbers are computed by code. Only the conversation and design text go to OpenAI, "
    "never your result data.",
    "Reply to Copilot",
    "Send",
    "Stop",
    "Thinking...",
    "Views",
    "Dashboard",
    "Conditions",
    "From",
    "To",
    "Compute again",
    "Back to the saved analysis",
    "Computing...",
    "Pick conditions to compute again on those units only. The results are explored and "
    "never change the analysis.",
    "after the results",
    "Conversation",
    "Design document",
    "Download Markdown",
    "Download HTML",
    "The HTML file has a print button.",
    "Conversation record",
    "Continue this design",
    "On this page",
    "Nothing recorded yet.",
    "In conversation",
    "Confirm this design?",
    "Show the full confirmation screen",
    "Confirm",
    "Suggest changes",
    "What should change? (optional)",
    "yes",
    "no",
    "don't know",
    "Analyze results",
    "Report",
    "Results data",
    "Choose the results CSV: one row per randomized unit, or one row per group with totals. "
    "The design document lists the columns under Results data to collect.",
    "Choose file",
    "Column names and encoding",
    "Id column",
    "Variant column",
    "Encoding (blank: UTF-8, then CP949)",
    "A copy is saved in this experiment's data folder and stays on this computer. Only "
    "aggregates go to OpenAI, for the AI interpretation.",
    "Check the data",
    "Checking the data...",
    "Data checks passed.",
    "How the experiment ran",
    "Your answers are recorded as your statements; the data cannot check them.",
    "Add the AI interpretation (it cannot change the decision)",
    "Analyze",
    "Answer every question to analyze.",
    "Analyzing... The AI interpretation can take a little while.",
    "Make the report",
    "Analysis saved",
    "Analyze other data",
    # Baseline from past data, for a draft (D-57)
    "Baseline from past data",
    "Past data",
    "Choose a CSV from before the experiment: one row per randomized unit with its id and "
    "the primary metric's columns. The code computes the baseline and its standard "
    "deviation; the file stays on this computer and the AI never sees it.",
    "Compute the baseline",
    "Computing the baseline...",
    "Recorded in the design",
    # From the user's database (D-61)
    "From the database",
    "Query",
    "Write the query in this file in the experiment's folder. It runs as written, so use a "
    "read-only account, and name the columns as the design document lists them.",
    "Database",
    "Set EXPCOPILOT_DB_URL to your database's SQLAlchemy URL before starting the screen.",
    "Fetch from the database",
    "Fetching from the database...",
    # The flow view (D-77)
    "Flow",
    "Design",
    "Data",
    "Data quality checks",
    "Validity",
    "Decision",
    "Next action · a sentence set by code rules",
    "Check before launch · a list made by code",
    "Continue the design",
    "Upload the results or fetch them from the database",
    "New experiment with the same design",
    "See the reasons in the report",
    "Analyze again",
    "See the check-before-launch list in the report",
    "Explore the results in the dashboard",
    "Start designing a follow-up experiment",
    "A design conversation is running for this experiment.",
    "Open anyway",
    "Cancel",
    "Loading...",
    "Create a new experiment with this design?",
    "It is saved as confirmed in a new folder. This experiment's data, queries and analyses "
    "are not copied.",
    "Confirm and create",
    "Follow-up to",
    "The design and result summary of that experiment (aggregates only) go to the AI with "
    "your request. Raw data does not.",
    "Remove",
    "The buttons only open views of this tool. Launching, feature flags and traffic changes "
    "are up to you and your experiment platform.",
    # The AI connection (D-79)
    "Continue with ChatGPT",
    "Manage usage",
    "Sign in to ChatGPT in the page that opened.",
    "Open it again",
    "Using ChatGPT plan",
    "ChatGPT plan",
    "OpenAI API key",
    "No AI connected",
    "The sign-in has ended. Sign in again.",
    "Disconnect",
    "The design conversation needs an AI. Use your ChatGPT plan, or set OPENAI_API_KEY and "
    "restart.",
    "You're using your ChatGPT plan. The conversation and the AI interpretation count toward "
    "its usage.",
    "Got it",
    "Relayed by an AI assistant",  # the user's words over MCP (D-80)
    # Questions with options (D-81)
    "Recommended",
    "Measures",
    "Good",
    "Trade-off",
    "Write my own answer",
    "Answer with my picks",
    "Add a note, or write your own answer",
    DEMO_TITLE,
    DEMO_FOOT,
    DEMO_BANNER,
    DEMO_REFUSAL,
    DEMO_RECOMPUTE,
)
