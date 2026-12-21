-- Shared by the quick Claude features (ask.lua: <leader>? questions, edit.lua: <leader>cq edits):
-- the notes popup look, the input float, the cursor context, the vq call, n + x keymaps

local M = {}

-- Same look as the notes popup: editor background (blends in), amber border and title
local WINHIGHLIGHT = "FloatBorder:AskBorder,FloatTitle:AskTitle,FloatFooter:AskBorder,NormalFloat:AskFloat"

function M.style(win)
  vim.api.nvim_set_hl(0, "AskBorder", { fg = "#e0af68", bg = "NONE", default = true })
  vim.api.nvim_set_hl(0, "AskTitle", { fg = "#e0af68", bold = true, default = true })
  vim.api.nvim_set_hl(0, "AskFloat", { bg = "#1a1b26", default = true })
  vim.wo[win].winhighlight = WINHIGHLIGHT
  vim.wo[win].winblend = 10
end

local CONTEXT_LINES = 5 -- lines sent on each side of the cursor
local VISUAL_MODES = { v = "characterwise", V = "linewise", ["\22"] = "blockwise" }

-- Where the cursor is, so "how do I delete this word" gets keys for that exact spot: file type,
-- the lines around the cursor with <cursor> marking it, the word under it, the visual selection
function M.cursor_context(visual)
  local row, col = unpack(vim.api.nvim_win_get_cursor(0))
  local first = math.max(row - CONTEXT_LINES, 1)
  local lines = vim.api.nvim_buf_get_lines(0, first - 1, row + CONTEXT_LINES, false)
  local line = lines[row - first + 1]
  lines[row - first + 1] = line:sub(1, col) .. "<cursor>" .. line:sub(col + 1)

  local word = vim.fn.expand("<cword>")
  local parts = {
    "Context: my cursor in nvim, marked <cursor> (it is on the character after the mark); answer for this exact spot.",
    "Filetype: " .. (vim.bo.filetype ~= "" and vim.bo.filetype or "none") .. ", line " .. row
      .. ", word under the cursor: " .. (word ~= "" and word or "none"),
    "```",
    table.concat(lines, "\n"),
    "```",
  }

  if visual then
    local mode = vim.fn.visualmode()
    local from, to = vim.fn.getpos("'<"), vim.fn.getpos("'>")
    vim.list_extend(parts, {
      "Visual selection (lines " .. from[2] .. "-" .. to[2] .. ", " .. VISUAL_MODES[mode]
        .. "; asking left visual mode, `gv` reselects it):",
      "```",
      table.concat(vim.fn.getregion(from, to, { type = mode }), "\n"),
      "```",
    })
  end
  return table.concat(parts, "\n")
end

-- Input float at the cursor, like the notes popup: Enter or C-s submits the text (if any) to
-- on_submit, q (normal mode) closes
function M.input(title, action, on_submit)
  local input_buf = vim.api.nvim_create_buf(false, true)
  local input_win = vim.api.nvim_open_win(input_buf, true, {
    relative = "cursor",
    row = 1,
    col = 0,
    width = math.min(80, vim.api.nvim_win_get_width(0) - 10),
    height = 3,
    style = "minimal",
    border = "rounded",
    title = title,
    title_pos = "left",
    footer = " Enter " .. action .. "  q close ",
    footer_pos = "left",
  })
  vim.bo[input_buf].buftype = "nofile"
  vim.wo[input_win].wrap = true
  vim.wo[input_win].linebreak = true
  M.style(input_win)
  vim.cmd("startinsert")

  local function submit()
    local text = vim.trim(table.concat(vim.api.nvim_buf_get_lines(input_buf, 0, -1, false), " "))
    vim.api.nvim_win_close(input_win, true)
    vim.cmd("stopinsert")
    if text ~= "" then on_submit(text) end
  end

  vim.keymap.set({ "i", "n" }, "<CR>", submit, { buffer = input_buf, desc = action })
  vim.keymap.set({ "i", "n" }, "<C-s>", submit, { buffer = input_buf, desc = action })
  vim.keymap.set("n", "q", function() vim.api.nvim_win_close(input_win, true) end,
    { buffer = input_buf, desc = "Close" })
end

-- Run vq with args in the background: on_output(stdout) when it succeeds, else an ERROR
-- notification with its exit code and stderr
function M.vq(args, on_output)
  vim.system(vim.list_extend({ "vq" }, args), { text = true }, function(res)
    vim.schedule(function()
      if res.code ~= 0 then
        local msg = "vq failed (exit " .. res.code .. ")"
        local detail = vim.trim(res.stderr or "")
        if detail ~= "" then msg = msg .. "\n" .. detail end
        vim.notify(msg, vim.log.levels.ERROR)
        return
      end
      on_output(res.stdout)
    end)
  end)
end

-- Map lhs in normal and visual mode; fn(visual) runs once visual mode is left ('< and '> set)
function M.map(lhs, desc, fn)
  vim.keymap.set("n", lhs, function() fn(false) end, { desc = desc })
  vim.keymap.set("x", lhs, function()
    vim.cmd("normal! \27") -- leave visual mode: '< and '> only update then
    fn(true)
  end, { desc = desc .. " (with the selection)" })
end

return M
