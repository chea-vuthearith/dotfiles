local stub = tern.plugin.dir .. "/dispatch"
return { host = "local", dispatch = stub, plan = { stub, "plan" }, pair = { stub, "pair" }, answer_ms = 3000, slow_ms = 600000 }
