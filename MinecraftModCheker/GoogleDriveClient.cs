using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace MinecraftModCheker;

/// <summary>
/// Мінімальний клієнт Google Drive API v3 з авторизацією через Service Account
/// (JWT, доступ лише на читання).
/// </summary>
public sealed class GoogleDriveClient
{
    private const string DriveScope = "https://www.googleapis.com/auth/drive.readonly";
    private const string FilesEndpoint = "https://www.googleapis.com/drive/v3/files";
    private const string GoogleAppsMimePrefix = "application/vnd.google-apps.";
    private const string EmbeddedKeyResource = "MinecraftModCheker.service-account.json";

    private static readonly HttpClient Http = new();
    private static readonly JsonSerializerOptions KeyJsonOptions = new() { PropertyNameCaseInsensitive = true };

    private readonly GoogleServiceAccountKey _key;

    private GoogleDriveClient(GoogleServiceAccountKey key) => _key = key;

    public static GoogleDriveClient FromServiceAccountFile(string path) =>
        FromServiceAccountJson(File.ReadAllText(path));

    public static GoogleDriveClient FromEmbeddedServiceAccount()
    {
        using var stream = typeof(GoogleDriveClient).Assembly.GetManifestResourceStream(EmbeddedKeyResource)
            ?? throw new InvalidOperationException(
                "Вбудований ключ не знайдено. Додайте service-account.json у папку проєкту та перезберіть програму.");
        using var reader = new StreamReader(stream);
        return FromServiceAccountJson(reader.ReadToEnd());
    }

    public static GoogleDriveClient FromServiceAccountJson(string json)
    {
        GoogleServiceAccountKey? key;
        try
        {
            key = JsonSerializer.Deserialize<GoogleServiceAccountKey>(json, KeyJsonOptions);
        }
        catch (JsonException)
        {
            key = null;
        }

        if (key is null || string.IsNullOrWhiteSpace(key.ClientEmail) || string.IsNullOrWhiteSpace(key.PrivateKey))
            throw new InvalidDataException("Вміст ключа Service Account має некоректний формат.");

        return new GoogleDriveClient(key);
    }

    public async Task<string> GetAccessTokenAsync()
    {
        var now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        var header = ToBase64Url(Encoding.UTF8.GetBytes("{\"alg\":\"RS256\",\"typ\":\"JWT\"}"));
        var claims = JsonSerializer.Serialize(new
        {
            iss = _key.ClientEmail,
            scope = DriveScope,
            aud = _key.TokenUri,
            iat = now,
            exp = now + 3600,
        });
        var unsignedToken = $"{header}.{ToBase64Url(Encoding.UTF8.GetBytes(claims))}";

        using var rsa = RSA.Create();
        rsa.ImportFromPem(_key.PrivateKey);
        var signature = ToBase64Url(rsa.SignData(
            Encoding.UTF8.GetBytes(unsignedToken), HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1));

        using var content = new FormUrlEncodedContent(new Dictionary<string, string>
        {
            ["grant_type"] = "urn:ietf:params:oauth:grant-type:jwt-bearer",
            ["assertion"] = $"{unsignedToken}.{signature}",
        });
        using var response = await Http.PostAsync(_key.TokenUri, content);
        var responseJson = await response.Content.ReadAsStringAsync();
        if (!response.IsSuccessStatusCode)
            throw new InvalidOperationException($"Google не прийняв ключ Service Account: {responseJson}");

        using var document = JsonDocument.Parse(responseJson);
        return document.RootElement.TryGetProperty("access_token", out var accessToken) && accessToken.GetString() is { } value
            ? value
            : throw new InvalidDataException("Google не повернув access token.");
    }

    /// <summary>
    /// Список звичайних файлів у папці. Підпапки, ярлики та документи Google
    /// (у них немає MD5, і вони не можуть бути модами) повертаються окремо як
    /// пропущені, а не обривають усю синхронізацію.
    /// </summary>
    public async Task<DriveListing> ListFilesAsync(string folderId, string token)
    {
        var files = new List<GoogleDriveFile>();
        var skipped = new List<string>();
        var query = $"'{folderId.Replace("'", "\\'")}' in parents and trashed = false";
        var fields = "nextPageToken,files(id,name,md5Checksum,mimeType)";
        string? pageToken = null;

        do
        {
            var url = $"{FilesEndpoint}?q={Uri.EscapeDataString(query)}&pageSize=1000&fields={Uri.EscapeDataString(fields)}";
            if (pageToken is not null)
                url += "&pageToken=" + Uri.EscapeDataString(pageToken);

            using var request = AuthorizedRequest(HttpMethod.Get, url, token);
            using var response = await Http.SendAsync(request);
            var json = await response.Content.ReadAsStringAsync();
            if (!response.IsSuccessStatusCode)
                throw new InvalidOperationException($"Не вдалося отримати список Google Drive: {json}");

            using var document = JsonDocument.Parse(json);
            foreach (var file in document.RootElement.GetProperty("files").EnumerateArray())
            {
                var name = file.GetProperty("name").GetString() ?? "";
                var mimeType = file.TryGetProperty("mimeType", out var mime) ? mime.GetString() : null;
                if (mimeType is not null && mimeType.StartsWith(GoogleAppsMimePrefix, StringComparison.Ordinal))
                {
                    skipped.Add(name);
                    continue;
                }

                var md5 = file.TryGetProperty("md5Checksum", out var hash) ? hash.GetString() : null;
                if (string.IsNullOrWhiteSpace(md5))
                    throw new InvalidDataException($"Google Drive не надав MD5 для {name}.");

                files.Add(new GoogleDriveFile(file.GetProperty("id").GetString()!, name, md5));
            }

            pageToken = document.RootElement.TryGetProperty("nextPageToken", out var next) ? next.GetString() : null;
        }
        while (!string.IsNullOrWhiteSpace(pageToken));

        return new DriveListing(files, skipped);
    }

    /// <summary>
    /// Завантажує файл у тимчасовий *.download, перевіряє MD5 і лише тоді
    /// замінює ним локальний файл — зіпсований мод ніколи не потрапить у папку.
    /// </summary>
    public async Task DownloadFileAsync(string id, string token, string destinationPath, string expectedMd5)
    {
        var temporaryPath = destinationPath + ".download";
        try
        {
            using var request = AuthorizedRequest(HttpMethod.Get, $"{FilesEndpoint}/{Uri.EscapeDataString(id)}?alt=media", token);
            using var response = await Http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead);
            response.EnsureSuccessStatusCode();
            Directory.CreateDirectory(Path.GetDirectoryName(destinationPath)!);

            await using (var source = await response.Content.ReadAsStreamAsync())
            await using (var destination = File.Create(temporaryPath))
            {
                await source.CopyToAsync(destination);
            }

            string actual;
            await using (var stream = File.OpenRead(temporaryPath))
            {
                actual = Convert.ToHexString(await MD5.HashDataAsync(stream));
            }

            if (!string.Equals(actual, expectedMd5, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException($"MD5 не збігається для {Path.GetFileName(destinationPath)}.");

            File.Move(temporaryPath, destinationPath, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporaryPath))
                File.Delete(temporaryPath);
        }
    }

    private static HttpRequestMessage AuthorizedRequest(HttpMethod method, string url, string token)
    {
        var request = new HttpRequestMessage(method, url);
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        return request;
    }

    private static string ToBase64Url(byte[] bytes) =>
        Convert.ToBase64String(bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_');
}

public sealed class GoogleServiceAccountKey
{
    [JsonPropertyName("client_email")]
    public string? ClientEmail { get; set; }

    [JsonPropertyName("private_key")]
    public string? PrivateKey { get; set; }

    [JsonPropertyName("token_uri")]
    public string TokenUri { get; set; } = "https://oauth2.googleapis.com/token";
}

public sealed record GoogleDriveFile(string Id, string Name, string Md5);

public sealed record DriveListing(IReadOnlyList<GoogleDriveFile> Files, IReadOnlyList<string> Skipped);
