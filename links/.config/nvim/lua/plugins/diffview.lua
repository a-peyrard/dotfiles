-- Conflict resolution UI (works with Git, Mercurial, and Sapling)
-- Run :DiffviewOpen during merge/rebase to see conflicted files in 3-way diff
return {
  "sindrets/diffview.nvim",
  dependencies = { "nvim-lua/plenary.nvim" },
  build = "git apply --ignore-whitespace ~/.config/nvim/patches/diffview-sapling.patch",
  cmd = { "DiffviewOpen", "DiffviewClose", "DiffviewFileHistory" },
  keys = {
    { "<leader>gd", "<cmd>DiffviewOpen<cr>", desc = "Open Diffview (conflicts)" },
    { "<leader>gD", "<cmd>DiffviewClose<cr>", desc = "Close Diffview" },
    -- Absolute path: % can be relative to a cwd outside the repo (a file opened through a
    -- symlinked repo in ~), which diffview resolves against the repo root: "No git history"
    { "<leader>gh", function()
      vim.cmd("DiffviewFileHistory " .. vim.fn.fnameescape(vim.fn.expand("%:p")))
    end, desc = "File history" },
    { "<leader>gH", "<cmd>DiffviewFileHistory<cr>", desc = "Branch history" },
  },
  config = function()
    local actions = require("diffview.actions")
    require("diffview").setup({
      enhanced_diff_hl = true,
      use_icons = true,
      hg_cmd = { "sl" },  -- Use Sapling instead of hg
      view = {
        merge_tool = {
          layout = "diff3_mixed",
          disable_diagnostics = true,
        },
      },
      keymaps = {
        view = {
          -- Conflict resolution (same style as git-conflict.nvim)
          { "n", "<leader>co", actions.conflict_choose("ours"), { desc = "Choose OURS" } },
          { "n", "<leader>ct", actions.conflict_choose("theirs"), { desc = "Choose THEIRS" } },
          { "n", "<leader>cb", actions.conflict_choose("base"), { desc = "Choose BASE" } },
          { "n", "<leader>ca", actions.conflict_choose("all"), { desc = "Choose ALL" } },
          { "n", "dx", actions.conflict_choose("none"), { desc = "Delete conflict" } },
          -- Navigation between conflicts
          { "n", "]x", actions.next_conflict, { desc = "Next conflict" } },
          { "n", "[x", actions.prev_conflict, { desc = "Previous conflict" } },
          -- Navigation between files
          { "n", "]f", actions.select_next_entry, { desc = "Next file" } },
          { "n", "[f", actions.select_prev_entry, { desc = "Previous file" } },
          -- Toggle file panel
          { "n", "<leader>e", actions.toggle_files, { desc = "Toggle file panel" } },
        },
        file_panel = {
          { "n", "j", actions.next_entry, { desc = "Next entry" } },
          { "n", "k", actions.prev_entry, { desc = "Previous entry" } },
          { "n", "<cr>", actions.select_entry, { desc = "Open entry" } },
          { "n", "q", "<cmd>DiffviewClose<cr>", { desc = "Close" } },
        },
      },
    })
  end,
}
