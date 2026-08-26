#nullable enable
namespace MinecraftModCheker;

partial class Form1
{
    private Label folderLabel = null!, activityTitleLabel = null!, statusCaptionLabel = null!, statusLabel = null!;
    private TextBox manifestUrlTextBox = null!, clientFolderTextBox = null!, logTextBox = null!;
    private Button browseButton = null!, syncButton = null!;
    private CheckBox removeExtraFilesCheckBox = null!;
    private ProgressBar progressBar = null!;

    private void InitializeComponent()
    {
        SuspendLayout();
        BackColor = Color.FromArgb(15, 23, 42); ClientSize = new Size(900, 620); Font = new Font("Segoe UI", 9F); ForeColor = Color.FromArgb(226, 232, 240); MinimumSize = new Size(760, 560); StartPosition = FormStartPosition.CenterScreen; Text = "Minecraft Mod Checker";
        var header = new Panel { Dock = DockStyle.Top, Height = 108, BackColor = Color.FromArgb(30, 41, 59) };
        header.Controls.Add(new Label { AutoSize = true, Font = new Font("Segoe UI", 20F, FontStyle.Bold), ForeColor = Color.White, Location = new Point(31, 18), Text = "Minecraft Mod Checker" });
        header.Controls.Add(new Label { AutoSize = true, Font = new Font("Segoe UI", 10F), ForeColor = Color.FromArgb(148, 163, 184), Location = new Point(34, 62), Text = "Синхронізуйте моди з вашою збіркою Google Drive" });

        var content = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(32, 22, 32, 25), BackColor = BackColor, ColumnCount = 1, RowCount = 2 };
        content.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F)); content.RowStyles.Add(new RowStyle(SizeType.Absolute, 177F)); content.RowStyles.Add(new RowStyle(SizeType.Percent, 100F));
        var modsCard = Card(); modsCard.Margin = new Padding(0, 0, 0, 16);
        var mods = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(20, 16, 20, 16), ColumnCount = 2, RowCount = 4 };
        mods.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F)); mods.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 126F));
        mods.RowStyles.Add(new RowStyle(SizeType.Absolute, 28F)); mods.RowStyles.Add(new RowStyle(SizeType.Absolute, 36F)); mods.RowStyles.Add(new RowStyle(SizeType.Absolute, 29F)); mods.RowStyles.Add(new RowStyle(SizeType.Percent, 100F));
        folderLabel = new Label { AutoSize = true, Font = new Font("Segoe UI", 11F, FontStyle.Bold), ForeColor = Color.FromArgb(248, 250, 252), Text = "Локальна папка mods", Dock = DockStyle.Fill };
        clientFolderTextBox = new TextBox { Dock = DockStyle.Fill, BackColor = Color.FromArgb(51, 65, 85), BorderStyle = BorderStyle.FixedSingle, ForeColor = Color.White, Margin = new Padding(0, 2, 10, 4) };
        browseButton = new Button { Dock = DockStyle.Fill, BackColor = Color.FromArgb(71, 85, 105), FlatStyle = FlatStyle.Flat, ForeColor = Color.White, Text = "Обрати папку", UseVisualStyleBackColor = false, Margin = new Padding(0, 2, 0, 4) }; browseButton.FlatAppearance.BorderSize = 0; browseButton.Click += browseButton_Click;
        removeExtraFilesCheckBox = new CheckBox { AutoSize = true, Checked = true, ForeColor = Color.FromArgb(203, 213, 225), Text = "Видаляти локальні моди, яких немає на Google Drive", UseVisualStyleBackColor = true, Dock = DockStyle.Fill };
        syncButton = new Button { BackColor = Color.FromArgb(34, 197, 94), FlatStyle = FlatStyle.Flat, Font = new Font("Segoe UI", 10F, FontStyle.Bold), ForeColor = Color.FromArgb(15, 23, 42), Text = "Перевірити й оновити", UseVisualStyleBackColor = false, AutoSize = true, Anchor = AnchorStyles.Left | AnchorStyles.Top }; syncButton.FlatAppearance.BorderSize = 0; syncButton.Click += syncButton_Click;
        mods.Controls.Add(folderLabel, 0, 0); mods.SetColumnSpan(folderLabel, 2); mods.Controls.Add(clientFolderTextBox, 0, 1); mods.Controls.Add(browseButton, 1, 1); mods.Controls.Add(removeExtraFilesCheckBox, 0, 2); mods.SetColumnSpan(removeExtraFilesCheckBox, 2); mods.Controls.Add(syncButton, 0, 3); mods.SetColumnSpan(syncButton, 2); modsCard.Controls.Add(mods);

        var activityCard = Card(); activityCard.Margin = Padding.Empty;
        var activity = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(20, 16, 20, 20), ColumnCount = 1, RowCount = 4 };
        activity.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F)); activity.RowStyles.Add(new RowStyle(SizeType.Absolute, 30F)); activity.RowStyles.Add(new RowStyle(SizeType.Absolute, 28F)); activity.RowStyles.Add(new RowStyle(SizeType.Absolute, 26F)); activity.RowStyles.Add(new RowStyle(SizeType.Percent, 100F));
        activityTitleLabel = new Label { AutoSize = true, Font = new Font("Segoe UI", 11F, FontStyle.Bold), ForeColor = Color.FromArgb(248, 250, 252), Text = "Активність", Dock = DockStyle.Fill };
        var statusPanel = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, Padding = new Padding(1, 3, 0, 0) };
        statusPanel.Controls.Add(new Panel { BackColor = Color.FromArgb(34, 197, 94), Size = new Size(9, 9), Margin = new Padding(0, 3, 10, 0) }); statusCaptionLabel = new Label { AutoSize = true, ForeColor = Color.FromArgb(148, 163, 184), Text = "СТАН", Margin = new Padding(0, 0, 12, 0) }; statusLabel = new Label { AutoSize = true, Font = new Font("Segoe UI", 9F, FontStyle.Bold), ForeColor = Color.FromArgb(226, 232, 240), Text = "Готово до перевірки" }; statusPanel.Controls.AddRange(new Control[] { statusCaptionLabel, statusLabel });
        progressBar = new ProgressBar { Dock = DockStyle.Fill, Margin = new Padding(0, 4, 0, 7) };
        logTextBox = new TextBox { Dock = DockStyle.Fill, BackColor = Color.FromArgb(15, 23, 42), BorderStyle = BorderStyle.FixedSingle, Font = new Font("Cascadia Mono", 9F), ForeColor = Color.FromArgb(148, 163, 184), Multiline = true, ReadOnly = true, ScrollBars = ScrollBars.Vertical };
        activity.Controls.Add(activityTitleLabel, 0, 0); activity.Controls.Add(statusPanel, 0, 1); activity.Controls.Add(progressBar, 0, 2); activity.Controls.Add(logTextBox, 0, 3); activityCard.Controls.Add(activity);
        manifestUrlTextBox = new TextBox { Visible = false }; content.Controls.Add(modsCard, 0, 0); content.Controls.Add(activityCard, 0, 1); content.Controls.Add(manifestUrlTextBox, 0, 1);
        Controls.Add(content); Controls.Add(header); ResumeLayout(false);
    }
    private static Panel Card() => new() { BackColor = Color.FromArgb(30, 41, 59), Dock = DockStyle.Fill };
}
