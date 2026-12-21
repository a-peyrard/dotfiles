-- Set leader key to Space BEFORE loading anything else
vim.g.mapleader = " "
vim.g.maplocalleader = " "

-- Load options and environment setup first
require("config.options")

-- Load general keybindings
require("config.keymaps")

-- Conditional loading: VSCode vs Full Neovim
if vim.g.vscode then
  -- VSCode mode: load minimal plugin config
  require("vscode_config")
else
  -- Full Neovim mode: load all plugins
  require("config.lazy")
end

-- UUID-based session pairing for nvc.
-- If spawned by nvc, NVC_SESSION_ID is set. Otherwise generate one.
-- Socket: nvim-claude-$USER-$UUID.sock, lookup: nvc-me-$TMUX_PANE → UUID (so nvc can find us),
-- both in $NVC_TMPDIR or /tmp (claude/paths.lua)
-- Skipped for --headless runs so scripts don't clobber the pane's pairing, and for an nvim that
-- must not take the pane over (pairing_taken): at exit it would delete the owner's file.
local function pairing_taken()
  -- Started by another nvim (its :terminal, a job: $NVIM is set): it inherits that nvim's
  -- session id and pane (2026-10-21: a pane kept its socket but lost its pairing file)
  if vim.env.NVIM then return true end
  -- The pane's file names another session whose nvim answers: a paired Claude pane's prompt
  -- editor (Ctrl+G), a commit editor. A file naming a dead session is taken over.
  local paths = require("claude.paths")
  local f = io.open(paths.tmp("nvc-me-" .. vim.env.TMUX_PANE), "r")
  if not f then return false end
  local id = (f:read("*a") or ""):gsub("%s+$", "")   -- nvc writes these with echo: a newline
  f:close()
  if id == "" or id == vim.env.NVC_SESSION_ID then return false end
  local sock = paths.tmp("nvim-claude-" .. (vim.env.USER or "unknown") .. "-" .. id .. ".sock")
  local ok, chan = pcall(vim.fn.sockconnect, "pipe", sock)
  if ok and chan > 0 then
    vim.fn.chanclose(chan)
    return true
  end
  return false
end

if vim.env.TMUX_PANE and not vim.tbl_contains(vim.v.argv, "--headless") and not pairing_taken() then
  local session_id = vim.env.NVC_SESSION_ID
  if not session_id or session_id == "" then
    local f = io.open("/dev/urandom", "rb")
    if f then
      local bytes = f:read(4)
      f:close()
      session_id = bytes:gsub(".", function(c) return string.format("%02x", string.byte(c)) end)
    else
      session_id = string.format("%08x", math.random(0, 0xFFFFFFFF))
    end
    vim.env.NVC_SESSION_ID = session_id
  end

  local paths = require("claude.paths")
  local sock = paths.tmp("nvim-claude-" .. (vim.env.USER or "unknown") .. "-" .. session_id .. ".sock")
  pcall(vim.fn.serverstart, sock)

  local me = paths.tmp("nvc-me-" .. vim.env.TMUX_PANE)
  local mf = io.open(me, "w")
  if mf then mf:write(session_id); mf:close() end

  -- Remove it on exit (the pane can outlive nvim), unless another session took the pane over
  vim.api.nvim_create_autocmd("VimLeavePre", {
    callback = function()
      local f = io.open(me, "r")
      local owner = f and f:read("*a")
      if f then f:close() end
      if owner == session_id then os.remove(me) end
    end,
  })
end

-- Load private/work configuration if it exists
-- Private config location: ~/.config/nvim.private/init.lua
local private_config = vim.fn.expand('~/.config/nvim.private/init.lua')
if vim.fn.filereadable(private_config) == 1 then
  dofile(private_config)
end
