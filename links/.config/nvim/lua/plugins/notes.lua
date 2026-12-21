-- Inline notes system using vim.diagnostic
-- Works standalone (cwd-based notes) or with review mode (diff-scoped via vim.g.review_diff_id)
-- Displays notes as HINT diagnostics → lsp_lines, trouble, signs, scrollbar all work for free
-- Notes are identified by integer IDs (not line numbers) and tracked via extmarks for edit resilience;
-- after a reload from disk they are found again by their text (see "Follow the text")
return {
  dir = vim.fn.stdpath("config") .. "/lua/local/notes",
  name = "notes",
  virtual = true,
  lazy = false,
  config = function()
    local diag_ns = vim.api.nvim_create_namespace("review_notes")
    local track_ns = vim.api.nvim_create_namespace("review_notes_track")

    vim.diagnostic.config({
      signs = {
        text = {
          [vim.diagnostic.severity.HINT] = "💬",
        },
      },
    }, diag_ns)

    local paths = require("claude.paths")

    local function review_notes_file(id)
      return paths.tmp("nvc-review-" .. id .. ".md")
    end

    local function cwd_notes_file()
      local cwd_key = vim.fn.getcwd():gsub("/", "_"):gsub("^_", "")
      return paths.tmp("nvc-notes-" .. cwd_key .. ".md")
    end

    local function notes_file()
      local id = vim.g.review_diff_id
      if id and id ~= "" then
        return review_notes_file(id)
      end
      return cwd_notes_file()
    end

    local notes_store = {} -- key = integer ID
    local next_id = 0
    -- Notes files this nvim writes (key = path): a note is bound to the scope file it was
    -- created in, so it never moves to another scope's file when nvim changes cwd or review
    local owned_scopes = {}

    -- 1-based line: live from the extmark while the buffer is loaded, else the last
    -- known line (snapshotted on BufUnload, see "Follow the text" below).
    -- An invalid extmark means its line was deleted in nvim: the note is orphaned (undo restores it)
    local function get_note_line(note)
      if note.extmark_id and vim.api.nvim_buf_is_loaded(note.bufnr) then
        local ok, mark = pcall(vim.api.nvim_buf_get_extmark_by_id, note.bufnr, track_ns, note.extmark_id,
          { details = true })
        if ok and mark and #mark > 0 then
          note.orphaned = mark[3].invalid
          if not note.orphaned then note.line = mark[1] + 1 end
        end
      end
      return note.line
    end

    -- Line where a note shows in its buffer: an orphan's last known line can be past the end
    local function shown_line(note)
      return math.min(get_note_line(note), vim.api.nvim_buf_line_count(note.bufnr))
    end

    local function write_notes(path, ids)
      local f = io.open(path, "w")
      if not f then return end

      table.sort(ids)
      for _, id in ipairs(ids) do
        local note = notes_store[id]
        local line = get_note_line(note) or "?"
        f:write("## [" .. id .. "] " .. note.abs_path .. ":" .. line .. (note.orphaned and " (orphaned)" or "") .. "\n")
        f:write("```\n" .. note.code_context .. "\n```\n")
        f:write(note.comment .. "\n\n")
      end
      f:close()
    end

    -- Inverse of write_notes (the format is a contract: `nvc notes` prints these files)
    local function parse_notes(content)
      local notes, note, stage = {}, nil, nil
      for _, l in ipairs(vim.split(content, "\n")) do
        local header, orphaned = l:gsub(" %(orphaned%)$", "")
        local id, path, line = header:match("^## %[(%d+)%] (.+):([%d?]+)$")
        if id and stage ~= "code" then
          note = { id = tonumber(id), abs_path = path, line = tonumber(line) or 1, code = {}, comment = {},
            orphaned = orphaned > 0 or nil }
          table.insert(notes, note)
          stage = "fence"
        elseif stage == "fence" then
          stage = "code" -- the opening ```
        elseif stage == "code" then
          if l == "```" then stage = "comment" else table.insert(note.code, l) end
        elseif stage == "comment" then
          table.insert(note.comment, l)
        end
      end

      for _, n in ipairs(notes) do
        while #n.comment > 0 and n.comment[#n.comment] == "" do table.remove(n.comment) end
        n.code_context = table.concat(n.code, "\n")
        n.comment = table.concat(n.comment, "\n")
      end
      return notes
    end

    local function read_file(path)
      local f = io.open(path, "r")
      if not f then return nil end
      local content = f:read("*a")
      f:close()
      return content ~= "" and content or nil
    end

    local function rel_path_of(file)
      local repo_root = vim.fs.root(file, ".hg") or vim.fs.root(file, ".git")
      return repo_root and file:sub(#repo_root + 2) or file
    end

    -- Rewrite each owned scope file with its own notes; a scope left without notes loses its file
    local function flush_notes_to_file()
      local ids_by_scope = {}
      for id, note in pairs(notes_store) do
        ids_by_scope[note.scope_file] = ids_by_scope[note.scope_file] or {}
        table.insert(ids_by_scope[note.scope_file], id)
      end

      for scope_file in pairs(owned_scopes) do
        if ids_by_scope[scope_file] then
          write_notes(scope_file, ids_by_scope[scope_file])
        else
          os.remove(scope_file)
          owned_scopes[scope_file] = nil
        end
      end
    end

    local function refresh_diagnostics(bufnr)
      local diagnostics = {}
      for _, note in pairs(notes_store) do
        if note.bufnr == bufnr then
          local line = shown_line(note)
          if line then
            local message = note.comment
            if note.orphaned then
              message = 'orphaned (text gone): "' .. vim.split(note.code_context, "\n")[1] .. '"\n' .. message
            end
            table.insert(diagnostics, {
              lnum = line - 1,
              col = 0,
              message = message,
              severity = vim.diagnostic.severity.HINT,
              source = "notes",
            })
          end
        end
      end
      vim.diagnostic.set(diag_ns, bufnr, diagnostics)
    end

    local function refresh_all_diagnostics()
      local seen = {}
      for _, note in pairs(notes_store) do
        if not seen[note.bufnr] and vim.api.nvim_buf_is_loaded(note.bufnr) then
          seen[note.bufnr] = true
          refresh_diagnostics(note.bufnr)
        end
      end
    end

    -- ========================================================================
    -- Follow the text: a reload from disk (:checktime, :edit) keeps extmarks at their old rows,
    -- and :bdelete / :bwipeout lose them. So each note keeps an anchor (its lines and the lines
    -- around them), and is found again by it whenever its file is read: reload, reopen, restart.
    -- Text gone → the note stays, orphaned, at its last known line.
    -- ========================================================================

    local anchor_group = vim.api.nvim_create_augroup("notes_anchor", { clear = true })
    local CONTEXT = 2 -- lines kept on each side of a note's text, to tell repeated text apart

    -- The note's text and context, as they are now in its buffer
    local function snapshot(note)
      local first = note.line - 1
      local last = first + #vim.split(note.code_context, "\n")
      note.anchor = {
        text = vim.api.nvim_buf_get_lines(note.bufnr, first, last, false),
        before = vim.api.nvim_buf_get_lines(note.bufnr, math.max(first - CONTEXT, 0), first, false),
        after = vim.api.nvim_buf_get_lines(note.bufnr, last, last + CONTEXT, false),
      }
    end

    -- Number of context lines that still surround the text found at line i
    local function context_score(lines, i, anchor)
      local score = 0
      for k, l in ipairs(anchor.before) do
        if lines[i - #anchor.before + k - 1] == l then score = score + 1 end
      end
      for k, l in ipairs(anchor.after) do
        if lines[i + #anchor.text + k - 1] == l then score = score + 1 end
      end
      return score
    end

    -- Line where the anchor's text is (most context lines, then nearest to hint), or nil
    local function find_anchor(lines, anchor, hint)
      local best, best_score, best_dist
      for i = 1, #lines - #anchor.text + 1 do
        local text = lines[i] == anchor.text[1] and vim.list_slice(lines, i, i + #anchor.text - 1)
        if text and vim.deep_equal(text, anchor.text) then
          local score, dist = context_score(lines, i, anchor), math.abs(i - hint)
          if not best or score > best_score or (score == best_score and dist < best_dist) then
            best, best_score, best_dist = i, score, dist
          end
        end
      end
      return best
    end

    -- Anchor the note where its text now is in bufnr (lines = the buffer's lines), else orphan it
    local function relocate(note, bufnr, lines)
      local hint = get_note_line(note)
      if note.extmark_id then pcall(vim.api.nvim_buf_del_extmark, note.bufnr, track_ns, note.extmark_id) end
      note.bufnr, note.extmark_id = bufnr, nil

      -- Restored from the notes file: no context, its snippet only
      local anchor = note.anchor or { text = vim.split(note.code_context, "\n"), before = {}, after = {} }
      local line = find_anchor(lines, anchor, hint)
      note.orphaned = not line or nil
      if line then
        note.line = line
        note.extmark_id = vim.api.nvim_buf_set_extmark(bufnr, track_ns, line - 1, 0, { invalidate = true })
        snapshot(note)
      end
    end

    -- autoread only reloads an unmodified buffer, whose text is the last one read or written:
    -- refresh anchors on write, so a reload still finds text edited in nvim
    vim.api.nvim_create_autocmd("BufWritePost", {
      group = anchor_group,
      callback = function(args)
        for _, note in pairs(notes_store) do
          if note.bufnr == args.buf and note.extmark_id then
            get_note_line(note)
            if not note.orphaned then snapshot(note) end
          end
        end
      end,
    })

    -- Show an edit that deletes a note's line (or its undo) at once: the diagnostic would
    -- otherwise slide to the next line, unmarked, until the next refresh
    vim.api.nvim_create_autocmd("TextChanged", {
      group = anchor_group,
      callback = function(args)
        for _, note in pairs(notes_store) do
          if note.bufnr == args.buf and note.extmark_id then
            local was_orphaned = note.orphaned
            get_note_line(note)
            if note.orphaned ~= was_orphaned then return refresh_diagnostics(args.buf) end
          end
        end
      end,
    })

    vim.api.nvim_create_autocmd("BufUnload", {
      group = anchor_group,
      callback = function(args)
        for _, note in pairs(notes_store) do
          if note.bufnr == args.buf and note.extmark_id then
            get_note_line(note)
            pcall(vim.api.nvim_buf_del_extmark, args.buf, track_ns, note.extmark_id)
            note.extmark_id = nil
          end
        end
      end,
    })

    vim.api.nvim_create_autocmd("BufReadPost", {
      group = anchor_group,
      callback = function(args)
        local path = vim.api.nvim_buf_get_name(args.buf)
        local lines
        for _, note in pairs(notes_store) do
          if note.abs_path == path then
            lines = lines or vim.api.nvim_buf_get_lines(args.buf, 0, -1, false)
            relocate(note, args.buf, lines)
          end
        end
        if lines then refresh_diagnostics(args.buf) end
      end,
    })

    -- ========================================================================
    -- Restore after a restart: load a scope's file (once) when the scope becomes active —
    -- startup, cwd change, review start (Notes.load from claude/review.lua). Notes attach to
    -- their buffer now if it is loaded, else on BufReadPost above.
    -- ========================================================================

    local function load_scope(scope_file)
      if owned_scopes[scope_file] then return end
      local content = read_file(scope_file)
      if not content then return end
      owned_scopes[scope_file] = true

      for _, parsed in ipairs(parse_notes(content)) do
        local id = parsed.id
        if notes_store[id] then id = next_id + 1 end -- taken by a note of another scope
        next_id = math.max(next_id, id)
        local note = {
          bufnr = -1,
          line = parsed.line,
          abs_path = parsed.abs_path,
          rel_path = rel_path_of(parsed.abs_path),
          comment = parsed.comment,
          code_context = parsed.code_context,
          scope_file = scope_file,
          orphaned = parsed.orphaned,
        }
        notes_store[id] = note
        local bufnr = vim.fn.bufnr(parsed.abs_path)
        if bufnr ~= -1 and vim.api.nvim_buf_is_loaded(bufnr) then
          relocate(note, bufnr, vim.api.nvim_buf_get_lines(bufnr, 0, -1, false))
        end
      end
      refresh_all_diagnostics()
    end

    local function load_active_scope()
      load_scope(notes_file())
    end

    vim.api.nvim_create_autocmd("DirChanged", { group = anchor_group, callback = load_active_scope })
    load_active_scope()

    -- ========================================================================
    -- Add / Edit / Delete notes
    -- ========================================================================

    local function add_note(visual, prefill, edit_id)
      local file = vim.fn.expand("%:p")
      local scope_file = notes_file()
      local rel_path = rel_path_of(file)

      local bufnr = vim.fn.bufnr()
      local start_line, end_line
      if visual then
        start_line = vim.fn.line("'<")
        end_line = vim.fn.line("'>")
      else
        start_line = vim.fn.line(".")
        end_line = start_line
      end

      local lines = vim.api.nvim_buf_get_lines(0, start_line - 1, end_line, false)
      local code_context = table.concat(lines, "\n")

      local location
      if start_line == end_line then
        location = rel_path .. ":" .. start_line
      else
        location = rel_path .. ":" .. start_line .. "-" .. end_line
      end

      vim.api.nvim_set_hl(0, "NotesBorder", { fg = "#e0af68", bg = "NONE", default = true })
      vim.api.nvim_set_hl(0, "NotesTitle", { fg = "#e0af68", bold = true, default = true })
      vim.api.nvim_set_hl(0, "NotesFloat", { bg = "#1a1b26", default = true })

      local input_buf = vim.api.nvim_create_buf(false, true)
      local win_width = math.min(80, vim.api.nvim_win_get_width(0) - 10)
      local input_win = vim.api.nvim_open_win(input_buf, true, {
        relative = "cursor",
        row = 1,
        col = 0,
        width = win_width,
        height = 5,
        style = "minimal",
        border = "rounded",
        title = " 📝 Note ",
        title_pos = "left",
        footer = " " .. location .. "  C-s save  q close ",
        footer_pos = "left",
      })
      vim.bo[input_buf].buftype = "nofile"
      vim.bo[input_buf].filetype = "markdown"
      vim.wo[input_win].wrap = true
      vim.wo[input_win].linebreak = true
      vim.wo[input_win].winblend = 10
      vim.api.nvim_win_set_option(
        input_win,
        "winhighlight",
        "FloatBorder:NotesBorder,FloatTitle:NotesTitle,FloatFooter:NotesBorder,NormalFloat:NotesFloat"
      )

      if prefill and prefill ~= "" then
        vim.api.nvim_buf_set_lines(input_buf, 0, -1, false, vim.split(prefill, "\n"))
        vim.cmd("startinsert!")
      else
        vim.cmd("startinsert")
      end

      local function save_note()
        local input_lines = vim.api.nvim_buf_get_lines(input_buf, 0, -1, false)
        while #input_lines > 0 and input_lines[#input_lines] == "" do
          table.remove(input_lines)
        end
        local comment = table.concat(input_lines, "\n")
        vim.api.nvim_win_close(input_win, true)
        vim.cmd("stopinsert")
        if comment == "" then return end

        if edit_id and notes_store[edit_id] then
          notes_store[edit_id].comment = comment
          notes_store[edit_id].code_context = code_context
        else
          next_id = next_id + 1
          local extmark_id = vim.api.nvim_buf_set_extmark(bufnr, track_ns, start_line - 1, 0, { invalidate = true })
          notes_store[next_id] = {
            bufnr = bufnr,
            extmark_id = extmark_id,
            line = start_line,
            abs_path = file,
            rel_path = rel_path,
            comment = comment,
            code_context = code_context,
            scope_file = scope_file,
          }
          snapshot(notes_store[next_id])
          owned_scopes[scope_file] = true
        end

        refresh_diagnostics(bufnr)
        flush_notes_to_file()
        vim.notify("Note saved: " .. location, vim.log.levels.INFO)
      end

      vim.keymap.set({ "i", "n" }, "<C-s>", save_note, { buffer = input_buf, desc = "Save note" })
      vim.keymap.set("n", "q", function()
        vim.api.nvim_win_close(input_win, true)
      end, { buffer = input_buf, desc = "Cancel note" })
    end

    local function find_note_at_cursor()
      local bufnr = vim.fn.bufnr()
      local cur_line = vim.fn.line(".")
      for id, note in pairs(notes_store) do
        if note.bufnr == bufnr then
          local line = shown_line(note)
          if line == cur_line then
            return id, note
          end
        end
      end
      return nil, nil
    end

    local function edit_note_at_cursor()
      local id, note = find_note_at_cursor()
      if not id then
        vim.notify("No note at this line", vim.log.levels.WARN)
        return
      end
      add_note(false, note.comment, id)
    end

    local function delete_note_at_cursor()
      local id, note = find_note_at_cursor()
      if not id then
        vim.notify("No note at this line", vim.log.levels.WARN)
        return
      end

      if note.extmark_id then
        vim.api.nvim_buf_del_extmark(note.bufnr, track_ns, note.extmark_id)
      end
      notes_store[id] = nil
      refresh_diagnostics(note.bufnr)
      flush_notes_to_file()
      vim.notify("Note " .. id .. " deleted", vim.log.levels.INFO)
    end

    local function list_notes()
      if vim.tbl_isempty(notes_store) then
        vim.notify("No notes yet", vim.log.levels.INFO)
        return
      end

      local pickers = require("telescope.pickers")
      local finders = require("telescope.finders")
      local actions = require("telescope.actions")
      local action_state = require("telescope.actions.state")
      local conf = require("telescope.config").values
      local previewers = require("telescope.previewers")

      local entries = {}
      for id, note in pairs(notes_store) do
        local line = get_note_line(note)
        if line then
          table.insert(entries, {
            id = id,
            bufnr = note.bufnr,
            lnum = line,
            abs_path = note.abs_path,
            rel_path = note.rel_path,
            comment = note.comment,
            code_context = note.code_context,
            display = "[" .. id .. "] " .. note.rel_path .. ":" .. line .. (note.orphaned and " (orphaned)" or "")
              .. " │ " .. note.comment:gsub("\n", " "),
          })
        end
      end

      table.sort(entries, function(a, b)
        if a.bufnr == b.bufnr then return a.lnum < b.lnum end
        return a.rel_path < b.rel_path
      end)

      local title = "Notes"
      if vim.g.review_diff_id and vim.g.review_diff_id ~= "" then
        title = "Review Notes (" .. vim.g.review_diff_id .. ")"
      end

      pickers
        .new({}, {
          prompt_title = title,
          finder = finders.new_table({
            results = entries,
            entry_maker = function(entry)
              return {
                value = entry,
                display = entry.display,
                ordinal = entry.display,
                bufnr = entry.bufnr,
                lnum = entry.lnum,
              }
            end,
          }),
          sorter = conf.generic_sorter({}),
          previewer = previewers.new_buffer_previewer({
            title = "Note",
            define_preview = function(self, entry)
              local note = entry.value
              local preview_lines = {
                "## [" .. note.id .. "] " .. note.rel_path .. ":" .. note.lnum,
                "",
                "```",
              }
              for _, l in ipairs(vim.split(note.code_context, "\n")) do
                table.insert(preview_lines, l)
              end
              table.insert(preview_lines, "```")
              table.insert(preview_lines, "")
              for _, l in ipairs(vim.split(note.comment, "\n")) do
                table.insert(preview_lines, l)
              end
              vim.api.nvim_buf_set_lines(self.state.bufnr, 0, -1, false, preview_lines)
              vim.bo[self.state.bufnr].filetype = "markdown"
            end,
          }),
          attach_mappings = function(prompt_bufnr)
            actions.select_default:replace(function()
              actions.close(prompt_bufnr)
              local selection = action_state.get_selected_entry()
              if selection then
                vim.cmd.edit(vim.fn.fnameescape(selection.value.abs_path))
                -- an orphan's last known line can be past the end of the file
                vim.api.nvim_win_set_cursor(0, { math.min(selection.lnum, vim.api.nvim_buf_line_count(0)), 0 })
                vim.cmd("normal! zz")
              end
            end)
            return true
          end,
        })
        :find()
    end

    local function clear_notes()
      os.remove(notes_file())
      for scope_file in pairs(owned_scopes) do
        os.remove(scope_file)
      end
      owned_scopes = {}
      for _, note in pairs(notes_store) do
        if note.extmark_id and vim.api.nvim_buf_is_loaded(note.bufnr) then
          pcall(vim.api.nvim_buf_del_extmark, note.bufnr, track_ns, note.extmark_id)
        end
      end
      for _, buf in ipairs(vim.api.nvim_list_bufs()) do
        if vim.api.nvim_buf_is_loaded(buf) then
          vim.diagnostic.reset(diag_ns, buf)
        end
      end
      notes_store = {}
      next_id = 0
      vim.notify("Notes cleared", vim.log.levels.INFO)
    end

    -- ========================================================================
    -- Remove note by ID (for nvc RPC)
    -- ========================================================================

    local function remove_note_by_id(id)
      local note = notes_store[id]
      if not note then
        vim.notify("No note with ID " .. id, vim.log.levels.WARN)
        return false
      end

      if vim.api.nvim_buf_is_loaded(note.bufnr) then
        if note.extmark_id then
          pcall(vim.api.nvim_buf_del_extmark, note.bufnr, track_ns, note.extmark_id)
        end
        notes_store[id] = nil
        refresh_diagnostics(note.bufnr)
      else
        notes_store[id] = nil
      end

      flush_notes_to_file()
      vim.notify("Note " .. id .. " removed", vim.log.levels.INFO)
      return true
    end

    -- ========================================================================
    -- Read notes as markdown (for nvc RPC)
    -- ========================================================================

    -- Diff id of the current commit in nvim's cwd (Phabricator id, else git hash)
    local function current_commit_id()
      local sl = vim.system({ "sl", "log", "--rev", ".", "--template", "{phabdiff}" },
        { text = true }):wait()
      if sl.code == 0 and vim.trim(sl.stdout) ~= "" then return vim.trim(sl.stdout) end
      local git = vim.system({ "git", "log", "-1", "--format=%H" }, { text = true }):wait()
      return git.code == 0 and vim.trim(git.stdout) or nil
    end

    -- Notes as markdown. Scope: explicit id > review context > current commit > cwd notes
    local function read_notes(id)
      -- Rewrite this nvim's notes with live lines first: edits move the extmarks, not the file.
      -- Skipped when it holds no notes, so a previous session's file is never deleted.
      if not vim.tbl_isempty(notes_store) then flush_notes_to_file() end

      if not id or id == "" then id = vim.g.review_diff_id end
      if not id or id == "" then id = current_commit_id() end
      local content = id and read_file(review_notes_file(id))
      return content or read_file(cwd_notes_file()) or "No notes found"
    end

    _G.Notes = {
      clear = clear_notes,
      remove = remove_note_by_id,
      read = read_notes,
      load = load_active_scope,
    }

    -- ========================================================================
    -- Keybindings
    -- ========================================================================

    vim.keymap.set("n", "<leader>nc", function() add_note(false) end, { desc = "Add note" })
    vim.keymap.set("v", "<leader>nc", function()
      vim.cmd("normal! \27") -- leave visual mode: '< and '> only update then
      add_note(true)
    end, { desc = "Add note (selection)" })
    vim.keymap.set("n", "<leader>nl", list_notes, { desc = "List notes" })
    vim.keymap.set("n", "<leader>nd", delete_note_at_cursor, { desc = "Delete note at cursor" })
    vim.keymap.set("n", "<leader>ne", edit_note_at_cursor, { desc = "Edit note at cursor" })
    vim.keymap.set("n", "<leader>nx", clear_notes, { desc = "Clear all notes" })
  end,
}
