-- The window half of ./two-hosts.sh: the popup, and commands that call link.luau and write what it says to $BOARD_TEST_LOG.
local link = require("./link")
require("./popup") -- ../window.luau

local said = {}
local function say(...)
	table.insert(said, table.concat({ ... }, " "))
	tern.fs.write(tern.getenv("BOARD_TEST_LOG") :: string, table.concat(said, "\n") .. "\n")
end

local function command(id: string, run: (cx: WindowCx) -> ())
	tern.command({ id = id, title = id, run = run })
end

for name, address in { a = tern.getenv("BOARD_TEST_A") :: string, b = tern.getenv("BOARD_TEST_B") :: string } do
	command("trust-" .. name, function(cx)
		for _, host in cx.hosts:list() do
			if host.address == address then
				cx.hosts:trust(host.id, host.detail.fingerprint)
			end
		end
	end)
end

command("add-b", function(cx)
	cx.hosts:add(tern.getenv("BOARD_TEST_B") :: string):next(function(_, err, cx)
		cx.hosts:switch(tern.getenv("BOARD_TEST_B") :: string)
		say("b", err or "added")
	end)
end)

command("to-b", function(cx)
	cx.hosts:switch(tern.getenv("BOARD_TEST_B") :: string)
end)

command("to-list", function(cx) -- as ctrl+h does
	for _, pane in cx.session:panes() do
		if pane.block == "beads-board.list" and pane.tab == cx.session:tab_of(cx.session:focused() :: number) then
			cx.layout:focus(pane.pane)
		end
	end
end)

command("shown", function(cx)
	say("shown", cx.hosts:current().address or "local")
end)

local stops = {}

command("watch", function(cx)
	table.insert(
		stops,
		link.watch(cx, function(board)
			say("board", tostring(#board.cards), "limit", tostring(board.workers.limit))
		end, function(why)
			say("lost", why)
		end)
	)
end)

command("follow", function(cx)
	table.insert(
		stops,
		link.follow(cx, "shop.6", function(entries)
			for _, entry in entries do
				say("follow", if entry.who then `{entry.who}: {entry.text}` else `head new={entry.new}`)
			end
		end, function(why)
			say("follow lost", why)
		end)
	)
end)

command("stop", function()
	for _, stop in stops do
		stop()
	end
	say("stopped")
end)

local function run(id: string, args: { string }, stdin: string?)
	command(id, function(cx)
		link.run(cx, args, stdin, function(status, out, err)
			say("run", id, tern.json.encode({ status, out, err }))
		end)
	end)
end
run("good", { "workers", "7" })
run("bad", { "nonsense" })
run("comment", { "comment", "shop.6" }, "hello from b")
