using System.Security.Cryptography;
using System.Text.Json;

namespace MinecraftModCheker;

public partial class Form1 : Form
{
    private static readonly string SettingsPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
        "MinecraftModChecker", "settings.json");

    public Form1()
    {
        InitializeComponent();
        LoadSettings();
    }

    private void browseButton_Click(object? sender, EventArgs e)
    {
        using var dialog = new FolderBrowserDialog { Description = "Оберіть папку mods вашого клієнта Minecraft" };
        if (dialog.ShowDialog(this) == DialogResult.OK)
        {
            clientFolderTextBox.Text = dialog.SelectedPath;
            SaveSettings();
        }
    }

    private async void syncButton_Click(object? sender, EventArgs e)
    {
        var folderId = "1RnswiA8_a2gawsEiDqvflwwLqhc1JcDH";
        var modsFolder = clientFolderTextBox.Text.Trim();
        if (string.IsNullOrWhiteSpace(folderId)) { ShowInputError("Вкажіть Google Drive Folder ID."); return; }
        if (string.IsNullOrWhiteSpace(modsFolder)) { ShowInputError("Оберіть папку mods."); return; }
        SetBusy(true); logTextBox.Clear();
        try
        {
            Directory.CreateDirectory(modsFolder);
            var drive = GoogleDriveClient.FromEmbeddedServiceAccount();
            Status("Авторизація в Google Drive…");
            var token = await drive.GetAccessTokenAsync();
            Status("Отримання списку модів…");
            var files = await drive.ListFilesAsync(folderId, token);
            if (files.Count == 0) throw new InvalidDataException("У папці Google Drive немає файлів модів.");
            var names = new HashSet<string>(files.Select(file => file.Name), StringComparer.OrdinalIgnoreCase);
            if (names.Count != files.Count) throw new InvalidDataException("У Google Drive є моди з однаковими назвами.");
            progressBar.Maximum = files.Count; progressBar.Value = 0;
            Log($"На Google Drive знайдено модів: {files.Count}.");
            for (var index = 0; index < files.Count; index++)
            {
                var file = files[index]; var localPath = GetSafeLocalPath(modsFolder, file.Name);
                if (File.Exists(localPath) && await HashMatchesAsync(localPath, file.Md5)) Log($"✓ Актуально: {file.Name}");
                else { Status($"Завантаження: {file.Name}"); await drive.DownloadFileAsync(file.Id, token, localPath, file.Md5); Log($"↓ Оновлено: {file.Name}"); }
                progressBar.Value = index + 1;
            }
            if (removeExtraFilesCheckBox.Checked) RemoveExtraMods(modsFolder, names);
            Status("Синхронізацію завершено."); Log("Готово. Папка mods відповідає папці Google Drive.");
        }
        catch (Exception exception) { Status("Помилка синхронізації."); Log($"ПОМИЛКА: {exception.Message}"); MessageBox.Show(this, exception.Message, "Не вдалося оновити моди", MessageBoxButtons.OK, MessageBoxIcon.Error); }
        finally { SetBusy(false); }
    }

    private static async Task<bool> HashMatchesAsync(string path, string expectedHash)
    { await using var stream = File.OpenRead(path); return string.Equals(Convert.ToHexString(await MD5.HashDataAsync(stream)), expectedHash, StringComparison.OrdinalIgnoreCase); }
    private static string GetSafeLocalPath(string root, string fileName)
    {
        if (Path.GetFileName(fileName) != fileName || string.IsNullOrWhiteSpace(fileName)) throw new InvalidDataException($"Некоректна назва файла на Google Drive: {fileName}");
        return Path.Combine(Path.GetFullPath(root), fileName);
    }
    private void RemoveExtraMods(string modsFolder, HashSet<string> driveNames)
    {
        Status("Видалення зайвих модів…");
        foreach (var localFile in Directory.EnumerateFiles(modsFolder, "*", SearchOption.TopDirectoryOnly))
        { var name = Path.GetFileName(localFile); if (!name.EndsWith(".download", StringComparison.OrdinalIgnoreCase) && !driveNames.Contains(name)) { File.Delete(localFile); Log($"× Видалено: {name}"); } }
    }
    private void ShowInputError(string text) => MessageBox.Show(this, text, "Потрібні дані", MessageBoxButtons.OK, MessageBoxIcon.Warning);
    private void SetBusy(bool busy)
    { syncButton.Enabled = !busy; browseButton.Enabled = !busy; manifestUrlTextBox.Enabled = !busy; clientFolderTextBox.Enabled = !busy; removeExtraFilesCheckBox.Enabled = !busy; }
    private void Status(string text) => statusLabel.Text = text;
    private void Log(string text) => logTextBox.AppendText($"[{DateTime.Now:HH:mm:ss}] {text}{Environment.NewLine}");

    private void LoadSettings()
    {
        var defaultModsFolder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), ".minecraft", "mods");
        try
        {
            if (!File.Exists(SettingsPath))
            {
                clientFolderTextBox.Text = defaultModsFolder;
                return;
            }

            var settings = JsonSerializer.Deserialize<AppSettings>(File.ReadAllText(SettingsPath));
            clientFolderTextBox.Text = string.IsNullOrWhiteSpace(settings?.ModsFolder) ? defaultModsFolder : settings.ModsFolder;
        }
        catch
        {
            clientFolderTextBox.Text = defaultModsFolder;
        }
    }

    private void SaveSettings()
    {
        var settingsDirectory = Path.GetDirectoryName(SettingsPath)!;
        Directory.CreateDirectory(settingsDirectory);
        var settings = new AppSettings { ModsFolder = clientFolderTextBox.Text.Trim() };
        File.WriteAllText(SettingsPath, JsonSerializer.Serialize(settings));
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        SaveSettings();
        base.OnFormClosing(e);
    }

    private void serviceKeyPathTextBox_TextChanged(object sender, EventArgs e)
    {

    }

    private void keyBrowseButton_Click(object sender, EventArgs e)
    {

    }
}

public sealed class AppSettings
{
    public string? ModsFolder { get; set; }
}
