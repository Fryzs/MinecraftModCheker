using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;


namespace MinecraftModCheker;

public sealed class GoogleDriveClient
{
    private static readonly HttpClient Http = new();
    private readonly GoogleServiceAccountKey _key;

    private GoogleDriveClient(GoogleServiceAccountKey key) => _key = key;

    public static GoogleDriveClient FromServiceAccountFile(string path)
    {
        var key = JsonSerializer.Deserialize<GoogleServiceAccountKey>(File.ReadAllText(path), new JsonSerializerOptions { PropertyNameCaseInsensitive = true });
        if (key is null || string.IsNullOrWhiteSpace(key.ClientEmail) || string.IsNullOrWhiteSpace(key.PrivateKey))
            throw new InvalidDataException("Файл ключа Service Account має некоректний формат.");
        return new GoogleDriveClient(key);
    }

    public static GoogleDriveClient FromEmbeddedServiceAccount()
    {
        const string resourceName = "MinecraftModCheker.service-account.json";
        using var stream = typeof(GoogleDriveClient).Assembly.GetManifestResourceStream(resourceName)
            ?? throw new InvalidOperationException("Вбудований ключ не знайдено. Додайте service-account.json у папку проєкту та перезберіть програму.");
        using var reader = new StreamReader(stream);
        return FromServiceAccountJson(reader.ReadToEnd());
    }

    public async Task<string> GetAccessTokenAsync()
    {
        var now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        var header = ToBase64Url("{\"alg\":\"RS256\",\"typ\":\"JWT\"}");
        var claims = JsonSerializer.Serialize(new { iss = _key.ClientEmail, scope = "https://www.googleapis.com/auth/drive.readonly", aud = _key.TokenUri, iat = now, exp = now + 3600 });
        var unsignedToken = $"{header}.{ToBase64Url(claims)}";
        using var rsa = RSA.Create();
        rsa.ImportFromPem(_key.PrivateKey);
        var signature = Convert.ToBase64String(rsa.SignData(Encoding.UTF8.GetBytes(unsignedToken), HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1)).TrimEnd('=').Replace('+', '-').Replace('/', '_');
        using var content = new FormUrlEncodedContent(new Dictionary<string, string>
        {
            ["grant_type"] = "urn:ietf:params:oauth:grant-type:jwt-bearer", ["assertion"] = $"{unsignedToken}.{signature}"
        });
        using var response = await Http.PostAsync(_key.TokenUri, content);
        var responseJson = await response.Content.ReadAsStringAsync();
        if (!response.IsSuccessStatusCode) throw new InvalidOperationException($"Google не прийняв ключ Service Account: {responseJson}");
        return JsonDocument.Parse(responseJson).RootElement.GetProperty("access_token").GetString() ?? throw new InvalidDataException("Google не повернув access token.");
    }

    public async Task<List<GoogleDriveFile>> ListFilesAsync(string folderId, string token)
    {
        var result = new List<GoogleDriveFile>(); string? pageToken = null;
        do
        {
            var query = $"'{folderId.Replace("'", "\\'")}' in parents and trashed = false";
            var url = $"https://www.googleapis.com/drive/v3/files?q={Uri.EscapeDataString(query)}&pageSize=1000&fields={Uri.EscapeDataString("nextPageToken,files(id,name,md5Checksum,mimeType)")}";
            if (pageToken is not null) url += "&pageToken=" + Uri.EscapeDataString(pageToken);
            using var request = AuthorizedRequest(HttpMethod.Get, url, token);
            using var response = await Http.SendAsync(request); var json = await response.Content.ReadAsStringAsync();
            if (!response.IsSuccessStatusCode) throw new InvalidOperationException($"Не вдалося отримати список Google Drive: {json}");
            using var document = JsonDocument.Parse(json);
            foreach (var file in document.RootElement.GetProperty("files").EnumerateArray())
            {
                if (file.GetProperty("mimeType").GetString() == "application/vnd.google-apps.folder") continue;
                var md5 = file.TryGetProperty("md5Checksum", out var hash) ? hash.GetString() : null;
                if (string.IsNullOrWhiteSpace(md5)) throw new InvalidDataException($"Google Drive не надав MD5 для {file.GetProperty("name").GetString()}.");
                result.Add(new GoogleDriveFile(file.GetProperty("id").GetString()!, file.GetProperty("name").GetString()!, md5));
            }
            pageToken = document.RootElement.TryGetProperty("nextPageToken", out var next) ? next.GetString() : null;
        } while (!string.IsNullOrWhiteSpace(pageToken));
        return result;
    }

    public static GoogleDriveClient FromServiceAccountJson(string json)
    {
        var key = JsonSerializer.Deserialize<GoogleServiceAccountKey>(
            json,
            new JsonSerializerOptions
            {
                PropertyNameCaseInsensitive = true
            });

        if (key is null ||
            string.IsNullOrWhiteSpace(key.ClientEmail) ||
            string.IsNullOrWhiteSpace(key.PrivateKey))
        {
            throw new InvalidDataException(
                "Вміст ключа Service Account має некоректний формат.");
        }

        return new GoogleDriveClient(key);
    }
    public async Task DownloadFileAsync(string id, string token, string destinationPath, string expectedMd5)
    {
        var temporaryPath = destinationPath + ".download";
        try
        {
            using var request = AuthorizedRequest(HttpMethod.Get, $"https://www.googleapis.com/drive/v3/files/{Uri.EscapeDataString(id)}?alt=media", token);
            using var response = await Http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead);
            response.EnsureSuccessStatusCode(); Directory.CreateDirectory(Path.GetDirectoryName(destinationPath)!);
            await using (var source = await response.Content.ReadAsStreamAsync())
            await using (var destination = File.Create(temporaryPath)) await source.CopyToAsync(destination);
            string actual;
            await using (var stream = File.OpenRead(temporaryPath))
                actual = Convert.ToHexString(await MD5.HashDataAsync(stream));
            if (!string.Equals(actual, expectedMd5, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException($"MD5 не збігається для {Path.GetFileName(destinationPath)}.");
            File.Move(temporaryPath, destinationPath, true);
        }
        finally { if (File.Exists(temporaryPath)) File.Delete(temporaryPath); }
    }

    private static HttpRequestMessage AuthorizedRequest(HttpMethod method, string url, string token)
    { var request = new HttpRequestMessage(method, url); request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token); return request; }
    private static string ToBase64Url(string value) => Convert.ToBase64String(Encoding.UTF8.GetBytes(value)).TrimEnd('=').Replace('+', '-').Replace('/', '_');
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
