-- The programs the board runs, and the Tern host they run on; tests/stub has its own version of this file. `dispatch
-- pause` waits up to 60 seconds for the dispatchers, so `answer_ms` must be longer.
return { host = "server", dispatch = "dispatch", plan = { "plan" }, pair = { "pair" }, answer_ms = 90000 }
