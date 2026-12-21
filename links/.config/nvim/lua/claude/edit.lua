-- Quick edits: <leader>cq sends an instruction with its target (the selection, else the paragraph
-- around the cursor) to `vq --edit`, a bare claude with no tools that only answers: an Ex command,
-- or replacement text. A command shows in a float (Enter runs it, q cancels); replacement text
-- opens the diff review (do / dp per hunk, <leader>aA accept all, <leader>ad reject). Nothing
-- changes before a key press, and u undoes it

local quick = require("claude.quick")

local M = {}

-- Lines the edit works on: the selection, else the paragraph around the cursor (between blank
-- lines), else (on a blank line) that line
local function target(visual)
  if visual then return vim.fn.line("'<"), vim.fn.line("'>"), "the selection" end
  local row = vim.fn.line(".")
  if vim.fn.getline(row):match("^%s*$") then return row, row, "the cursor line" end
  local first = vim.fn.search("^\\s*$", "bnW") + 1
  local last = vim.fn.search("^\\s*$", "nW")
  last = last == 0 and vim.fn.line("$") or last - 1
  return first, last, "the paragraph around the cursor"
end

-- The target, numbered (so a command can use its line numbers), then the cursor context
local function describe(first, last, what, context)
  local numbered = {}
  for i, line in ipairs(vim.api.nvim_buf_get_lines(0, first - 1, last, false)) do
    table.insert(numbered, (first + i - 1) .. ": " .. line)
  end
  return table.concat({
    "Edit target: lines " .. first .. "-" .. last .. " (" .. what .. ") of " .. vim.api.nvim_buf_line_count(0) .. ":",
    "```",
    table.concat(numbered, "\n"),
    "```",
    "",
    context,
  }, "\n")
end

-- The command and its explanation in a float at the cursor: Enter runs it on the buffer, q cancels
local function preview_command(edit, buf)
  local width = math.min(80, math.max(#edit.command, 40) + 2)
  local lines = { edit.command, "", edit.explanation or "" }
  local float_buf = vim.api.nvim_create_buf(false, true)
  vim.api.nvim_buf_set_lines(float_buf, 0, -1, false, lines)
  local win = vim.api.nvim_open_win(float_buf, true, {
    relative = "cursor",
    row = 1,
    col = 0,
    width = width,
    height = 2 + math.ceil(math.max(#lines[3], 1) / width),
    style = "minimal",
    border = "rounded",
    title = " ✎ Ex command ",
    title_pos = "left",
    footer = " Enter run  q cancel ",
    footer_pos = "left",
  })
  vim.wo[win].wrap = true
  vim.wo[win].linebreak = true
  quick.style(win)

  local function close()
    if vim.api.nvim_win_is_valid(win) then vim.api.nvim_win_close(win, true) end
  end
  vim.keymap.set("n", "<CR>", function()
    close()
    local ok, err = pcall(vim.api.nvim_buf_call, buf, function() vim.cmd(edit.command) end)
    if not ok then vim.notify("cq: " .. err, vim.log.levels.ERROR) end
  end, { buffer = float_buf, desc = "Run the command" })
  vim.keymap.set("n", "q", close, { buffer = float_buf, desc = "Cancel" })
end

-- The buffer with the target lines replaced, in the diff review (no Claude pane to report to)
local function review_replacement(edit, buf, first, last)
  local file = vim.api.nvim_buf_get_name(buf)
  if file == "" then
    vim.notify("cq: a rewrite needs a file (this buffer has no name)", vim.log.levels.ERROR)
    return
  end
  local lines = vim.api.nvim_buf_get_lines(buf, 0, -1, false)
  local proposed = vim.list_slice(lines, 1, first - 1)
  vim.list_extend(proposed, vim.split(edit.replacement, "\n"))
  vim.list_extend(proposed, vim.list_slice(lines, last + 1))
  local proposed_file = vim.fn.tempname()
  vim.fn.writefile(proposed, proposed_file)
  require("claude.diff_review").open(file, proposed_file, { report = false })
end

-- An answer without an edit (a question rather than an edit request) shows like <leader>?'s
-- answer: a float at the cursor that closes when it moves, not an error
local function show_answer(explanation, instruction)
  local _, win = vim.lsp.util.open_floating_preview(vim.split(explanation, "\n"), "markdown", {
    border = "rounded",
    title = " ✎ no edit: " .. instruction .. " ",
    max_width = 80,
    max_height = 20,
    focus_id = "cq_answer",
  })
  quick.style(win)
  vim.api.nvim_win_set_config(win, { footer = " questions: <leader>? ", footer_pos = "left" })
end

local function prompt(visual)
  -- Everything about the buffer is read now, before the input float becomes the current window
  local buf = vim.api.nvim_get_current_buf()
  local first, last, what = target(visual)
  local details = describe(first, last, what, quick.cursor_context(visual))

  quick.input(" ✎ Edit ", "edit", function(instruction)
    vim.notify("Editing: " .. instruction, vim.log.levels.INFO)
    quick.vq({ "--edit", instruction .. "\n\n" .. details }, function(stdout)
      local ok, edit = pcall(vim.json.decode, stdout)
      if not ok or type(edit) ~= "table" then
        vim.notify("cq: vq's answer isn't an edit: " .. vim.trim(stdout), vim.log.levels.ERROR)
      elseif type(edit.command) == "string" and edit.command ~= "" then
        preview_command(edit, buf)
      elseif type(edit.replacement) == "string" then
        review_replacement(edit, buf, first, last)
      else
        show_answer(edit.explanation or vim.trim(stdout), instruction)
      end
    end)
  end)
end

quick.map("<leader>cq", "Claude quick edit (vq --edit)", prompt)

return M
