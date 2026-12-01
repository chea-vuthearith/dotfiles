--!strict
-- Tern has no action to hide a widget: flip the `widgets` setting between the Agents widget and
-- none (bound to alt+w>shift+a in base/tern.nix, whose settings show it at start).

tern.command({
	id = "toggle",
	title = "Toggle Agents widget",
	run = function(cx)
		local shown = false
		for _, w in cx.settings:get("widgets") or {} do
			if w.id == "agents" then
				shown = true
			end
		end
		cx.settings:set("widgets", if shown then tern.json.array() else tern.json.array({ { id = "agents" } }))
	end,
})
