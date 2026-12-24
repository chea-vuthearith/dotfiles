--!strict
-- Opens the board in a tab, or jumps to it when it is open, also in another session (alt+w>b in base/tern.nix).

local BLOCK = "beads-board.board"

tern.command({
	id = "open",
	title = "Open the board",
	run = function(cx)
		for _, pane in cx.session:panes() do
			if pane.block == BLOCK and not pane.parked then
				for _, tab in cx.session:tabs() do
					if tab.id == pane.tab and tab.session ~= cx.sessions:current().id then
						cx.sessions:switch(tab.session)
					end
				end
				cx.layout:focus(pane.pane)
				return
			end
		end
		if not cx:new_block(BLOCK, nil, "tab") then
			cx:toast("error", "This machine has no board")
		end
	end,
})
