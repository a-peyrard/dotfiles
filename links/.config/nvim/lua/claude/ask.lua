-- Quick Neovim questions: <leader>? asks vq (a bare claude on the cheatsheet, 2-3 s), <leader>.
-- follows up (vq -c). The answer shows in a float at the cursor, like K (it closes when the cursor
-- moves); after a follow-up it holds the conversation, newest question on top. `vq` works in a
-- shell too, and shares the conversation: a follow-up continues the last question, asked anywhere

local quick = require("claude.quick")

local M = {}

-- The conversation shown in the float: vq's session id and its turns ({ question, answer })
local thread = { session = nil, turns = {} }

-- The session vq would continue: its last answer's (vq keeps it in its state dir)
local function last_session()
  local f = io.open((vim.env.VQ_STATE_DIR or vim.env.HOME .. "/.cache/vq") .. "/last-session")
  if not f then return nil end
  local id = vim.trim(f:read("*a"))
  f:close()
  return id
end

local function show_thread()
  local lines, newest = {}, 1
  for i, turn in ipairs(thread.turns) do
    if #thread.turns > 1 then
      if i > 1 then table.insert(lines, "") end
      newest = #lines + 1
      table.insert(lines, "## " .. turn.question)
    end
    vim.list_extend(lines, vim.split(turn.answer, "\n"))
  end

  local _, win = vim.lsp.util.open_floating_preview(lines, "markdown", {
    border = "rounded",
    title = " ? " .. thread.turns[#thread.turns].question .. " ",
    max_width = 80,
    max_height = 20,
    focus_id = "vq_answer",
  })
  quick.style(win)
  vim.api.nvim_win_set_config(win, { footer = " <leader>. follow-up ", footer_pos = "left" })

  -- Newest question on top (scrolloff 8 would keep 8 lines above it)
  vim.wo[win].scrolloff = 0
  vim.api.nvim_win_call(win, function()
    vim.api.nvim_win_set_cursor(win, { newest, 0 })
    vim.cmd("normal! zt")
  end)
end

---@param question string
---@param follow_up? boolean continue the last conversation (vq -c)
---@param context? string cursor context sent along (not shown in the float)
function M.ask(question, follow_up, context)
  vim.notify((follow_up and "Following up: " or "Asking: ") .. question, vim.log.levels.INFO)
  local text = context and question .. "\n\n" .. context or question

  quick.vq(follow_up and { "-c", text } or { text }, function(stdout)
    -- A follow-up joins the float's conversation only if vq continued that one: a question asked
    -- in a shell meanwhile started another, whose earlier turns this nvim never saw
    local session = last_session()
    if not follow_up or session ~= thread.session then thread.turns = {} end
    thread.session = session
    table.insert(thread.turns, { question = question, answer = vim.trim(stdout) })
    show_thread()
  end)
end

local function prompt(follow_up, visual)
  local context = quick.cursor_context(visual) -- before the input float becomes the current window
  quick.input(follow_up and " ? Follow-up " or " ? Ask ", "ask", function(question)
    M.ask(question, follow_up, context)
  end)
end

-- In visual mode the selection goes along too
quick.map("<leader>?", "Ask a Neovim question (vq)", function(visual) prompt(false, visual) end)
quick.map("<leader>.", "Follow up on the last question (vq -c)", function(visual) prompt(true, visual) end)

return M
