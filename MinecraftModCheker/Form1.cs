using System.Security.Cryptography;
using System.Text.Json;

namespace MinecraftModCheker;

public partial class Form1 : Form
{
    /// <summary>Папка Google Drive зі збіркою модів.</summary>
    private const string DriveFolderId = "1RnswiA8_a2gawsEiDqvflwwLqhc1JcDH";

    private const string TemporaryDownloadSuffix = ".download";

    private static readonly string SettingsPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
        "MinecraftModChecker", "settings.json");

    private static readonly string DefaultModsFolder = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
        ".minecraft", "mods");

    public Form1()
    {
        InitializeComponent();
        LoadSettings();
    }

    // ═══════════════════════════════════════════════════════════════════════
    //  UI
    // ═══════════════════════════════════════════════════════════════════════

    private void browseButton_Click(object? sender, EventArgs e)
    {
        using var dialog = new FolderBrowserDialog
        {
            Description = "Оберіть папку mods вашого клієнта Minecraft",
            UseDescriptionForTitle = true,
        };
        if (Directory.Exists(clientFolderTextBox.Text))
            dialog.InitialDirectory = clientFolderTextBox.Text;

        if (dialog.ShowDialog(this) == DialogResult.OK)
        {
            clientFolderTextBox.Text = dialog.SelectedPath;
            SaveSettings();
        }
    }

    private async void syncButton_Click(object? sender, EventArgs e)
    {
        var modsFolder = clientFolderTextBox.Text.Trim();
        if (string.IsNullOrWhiteSpace(modsFolder))
        {
            ShowInputError("Оберіть папку mods.");
            return;
        }

        SetBusy(true);
        logTextBox.Clear();
        try
        {
            await SyncAsync(modsFolder);
        }
        catch (Exception exception)
        {
            Status("Помилка синхронізації.");
            Log($"ПОМИЛКА: {exception.Message}");
            MessageBox.Show(this, exception.Message, "Не вдалося оновити моди",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        finally
        {
            SetBusy(false);
        }
    }

    private void ShowInputError(string text) =>
        MessageBox.Show(this, text, "Потрібні дані", MessageBoxButtons.OK, MessageBoxIcon.Warning);

    private void SetBusy(bool busy)
    {
        syncButton.Enabled = !busy;
        browseButton.Enabled = !busy;
        clientFolderTextBox.Enabled = !busy;
        removeExtraFilesCheckBox.Enabled = !busy;
        UseWaitCursor = busy;
    }

    private void Status(string text) => statusLabel.Text = text;

    private void Log(string text) =>
        logTextBox.AppendText($"[{DateTime.Now:HH:mm:ss}] {text}{Environment.NewLine}");

    // ═══════════════════════════════════════════════════════════════════════
    //  Синхронізація
    // ═══════════════════════════════════════════════════════════════════════

    private async Task SyncAsync(string modsFolder)
    {
        Directory.CreateDirectory(modsFolder);
        var drive = GoogleDriveClient.FromEmbeddedServiceAccount();

        Status("Авторизація в Google Drive…");
        var token = await drive.GetAccessTokenAsync();

        Status("Отримання списку модів…");
        var listing = await drive.ListFilesAsync(DriveFolderId, token);
        foreach (var skipped in listing.Skipped)
            Log($"! Пропущено (не файл моду): {skipped}");

        var files = listing.Files;
        if (files.Count == 0)
            throw new InvalidDataException("У папці Google Drive немає файлів модів.");

        var names = new HashSet<string>(files.Select(file => file.Name), StringComparer.OrdinalIgnoreCase);
        if (names.Count != files.Count)
            throw new InvalidDataException("У Google Drive є моди з однаковими назвами.");

        progressBar.Maximum = files.Count;
        progressBar.Value = 0;
        Log($"На Google Drive знайдено модів: {files.Count}.");

        int updated = 0;
        for (var index = 0; index < files.Count; index++)
        {
            var file = files[index];
            var localPath = GetSafeLocalPath(modsFolder, file.Name);

            if (File.Exists(localPath) && await HashMatchesAsync(localPath, file.Md5))
            {
                Log($"✓ Актуально: {file.Name}");
            }
            else
            {
                Status($"Завантаження ({index + 1}/{files.Count}): {file.Name}");
                await drive.DownloadFileAsync(file.Id, token, localPath, file.Md5);
                Log($"↓ Оновлено: {file.Name}");
                updated++;
            }
            progressBar.Value = index + 1;
        }

        int removed = removeExtraFilesCheckBox.Checked ? RemoveExtraMods(modsFolder, names) : 0;

        Status("Синхронізацію завершено.");
        Log($"Готово. Оновлено: {updated}, видалено: {removed}. Папка mods відповідає папці Google Drive.");
    }

    private static async Task<bool> HashMatchesAsync(string path, string expectedHash)
    {
        await using var stream = File.OpenRead(path);
        var actual = Convert.ToHexString(await MD5.HashDataAsync(stream));
        return string.Equals(actual, expectedHash, StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>Не дає імені файлу з Google Drive вийти за межі папки mods.</summary>
    private static string GetSafeLocalPath(string root, string fileName)
    {
        if (string.IsNullOrWhiteSpace(fileName) || Path.GetFileName(fileName) != fileName)
            throw new InvalidDataException($"Некоректна назва файла на Google Drive: {fileName}");
        return Path.Combine(Path.GetFullPath(root), fileName);
    }

    /// <summary>
    /// Видаляє локальні моди, яких немає на Google Drive.
    /// Файл, зайнятий запущеною грою, пропускається з попередженням замість
    /// того, щоб обривати всю синхронізацію.
    /// </summary>
    private int RemoveExtraMods(string modsFolder, HashSet<string> driveNames)
    {
        Status("Видалення зайвих модів…");
        int removed = 0;
        foreach (var localFile in Directory.EnumerateFiles(modsFolder, "*", SearchOption.TopDirectoryOnly))
        {
            var name = Path.GetFileName(localFile);
            if (name.EndsWith(TemporaryDownloadSuffix, StringComparison.OrdinalIgnoreCase) || driveNames.Contains(name))
                continue;

            try
            {
                File.Delete(localFile);
                Log($"× Видалено: {name}");
                removed++;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                Log($"! Не вдалося видалити {name}: {ex.Message} (можливо, гра запущена)");
            }
        }
        return removed;
    }

    // ═══════════════════════════════════════════════════════════════════════
    //  Налаштування
    // ═══════════════════════════════════════════════════════════════════════

    private void LoadSettings()
    {
        try
        {
            if (File.Exists(SettingsPath))
            {
                var settings = JsonSerializer.Deserialize<AppSettings>(File.ReadAllText(SettingsPath));
                if (!string.IsNullOrWhiteSpace(settings?.ModsFolder))
                {
                    clientFolderTextBox.Text = settings.ModsFolder;
                    return;
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            // Пошкоджені налаштування — просто беремо типову папку.
        }
        clientFolderTextBox.Text = DefaultModsFolder;
    }

    private void SaveSettings()
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(SettingsPath)!);
            var settings = new AppSettings { ModsFolder = clientFolderTextBox.Text.Trim() };
            File.WriteAllText(SettingsPath, JsonSerializer.Serialize(settings));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Не вдалося зберегти шлях — це не привід падати при закритті програми.
        }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        SaveSettings();
        base.OnFormClosing(e);
    }
}

public sealed class AppSettings
{
    public string? ModsFolder { get; set; }
}
