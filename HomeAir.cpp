#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <array>
#include <ctime>
#include <mutex>
#include <string>
#include "PluginInterface.h"

extern "C" IMAGE_DOS_HEADER __ImageBase;

namespace {
constexpr auto showEvent = L"Local\\TrafficMonitor.HomeAir.Show.v1";
constexpr auto setupHint = L"米家环境：请在插件选项中扫码并选择传感器。";

std::wstring localDirectory() {
    wchar_t directory[2048]{};
    DWORD size = GetEnvironmentVariableW(L"LOCALAPPDATA", directory, 2048);
    if (!size || size >= 2048) return {};
    return std::wstring(directory) + L"\\TrafficMonitor\\HomeAir\\";
}

bool launch(bool visible) {
    HANDLE event = OpenEventW(EVENT_MODIFY_STATE, FALSE, showEvent);
    if (event) {
        bool ok = !visible || SetEvent(event);
        CloseHandle(event);
        return ok;
    }
    wchar_t path[2048]{};
    DWORD size = GetModuleFileNameW(reinterpret_cast<HMODULE>(&__ImageBase), path, 2048);
    if (!size || size >= 2048) return false;
    std::wstring folder(path);
    folder.resize(folder.rfind(L'\\') + 1);
    std::wstring app = folder + L"HomeAir.exe";
    std::wstring command = L"\"" + app + (visible ? L"\" --settings " : L"\" --monitor ")
                         + std::to_wstring(GetCurrentProcessId());
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(app.c_str(), command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                        nullptr, folder.c_str(), &startup, &process)) return false;
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return true;
}

void settings(void* parent) {
    if (!launch(true)) {
        MessageBoxW(static_cast<HWND>(parent), L"无法启动设置。请确认 HomeAir.exe 与 HomeAir.dll 在同一目录。",
                    L"米家环境", MB_OK | MB_ICONWARNING);
    }
}

struct Snapshot {
    std::array<std::wstring, 4> values{L"--", L"--", L"--", L"--"};
    std::wstring tip = setupHint;
    long long expires = 0;
};

Snapshot readSnapshot(const std::wstring& file) {
    Snapshot state;
    state.tip = L"米家环境：等待读数，若长时间未更新请打开插件选项。";
    HANDLE input = CreateFileW(file.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                               nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (input == INVALID_HANDLE_VALUE) return state;
    wchar_t buffer[2048]{};
    DWORD bytes = 0;
    BOOL success = ReadFile(input, buffer, sizeof(buffer), &bytes, nullptr);
    CloseHandle(input);
    if (!success || !bytes || bytes % 2 || bytes == sizeof(buffer)) return state;
    std::wstring content(buffer, bytes / sizeof(wchar_t));
    size_t end = content.find(L'\n');
    if (end == std::wstring::npos || end > 12) return state;
    long long expires = _wtoi64(content.c_str());
    auto now = std::time(nullptr);
    if (expires < now || expires > now + 360) return state;
    Snapshot fresh;
    for (auto& value : fresh.values) {
        size_t begin = end + 1;
        end = content.find(L'\n', begin);
        if (end == std::wstring::npos || end == begin || end - begin > 20) return state;
        value = content.substr(begin, end - begin);
    }
    fresh.expires = expires;
    fresh.tip = content.substr(end + 1, 640);
    return fresh;
}

class Display final : public IPluginItem {
    const wchar_t *name, *id, *label, *sample;
    std::wstring& value;
    std::mutex& guard;
public:
    Display(const wchar_t* name, const wchar_t* id, const wchar_t* label, const wchar_t* sample,
            std::wstring& value, std::mutex& guard)
        : name(name), id(id), label(label), sample(sample), value(value), guard(guard) {}
    const wchar_t* GetItemName() const override { return name; }
    const wchar_t* GetItemId() const override { return id; }
    const wchar_t* GetItemLableText() const override { return label; }
    const wchar_t* GetItemValueSampleText() const override { return sample; }
    const wchar_t* GetItemValueText() const override {
        thread_local std::wstring copy;
        std::lock_guard<std::mutex> lock(guard);
        copy = value;
        return copy.c_str();
    }
    int OnMouseEvent(MouseEventType type, int, int, void* parent, int) override {
        if (type != MT_DBCLICKED) return 0;
        settings(parent);
        return 1;
    }
};

class HomeAir final : public ITMPlugin {
    const std::wstring folder = localDirectory();
    std::mutex guard;
    Snapshot state;
    ULONGLONG nextStart = 0;
    ULONGLONG lastCheck = 0;
    FILETIME modified{};
    Display items[4] = {
        {L"米家温度", L"HmAirTmp", L"温度 ", L"-88.8℃*", state.values[0], guard},
        {L"米家二氧化碳", L"HmAirCO2", L"CO₂ ", L"88888ppm*", state.values[1], guard},
        {L"米家湿度", L"HmAirHum", L"湿度 ", L"100%*", state.values[2], guard},
        {L"米家 PM2.5", L"HmAirPM2", L"PM2.5 ", L"8888μg/m³*", state.values[3], guard}
    };
public:
    IPluginItem* GetItem(int index) override {
        return index >= 0 && index < 4 ? &items[index] : nullptr;
    }
    const wchar_t* GetInfo(PluginInfoIndex index) override {
        switch (index) {
        case TMI_NAME: return L"米家环境 · HomeAir";
        case TMI_DESCRIPTION: return L"在插件选项中连接米家，选择温度、二氧化碳、湿度及 PM2.5 传感器。非官方插件。";
        case TMI_AUTHOR: return L"HomeAir";
        case TMI_VERSION: return L"1.0.0";
        default: return L"";
        }
    }
    const wchar_t* GetTooltipInfo() override {
        thread_local std::wstring copy;
        std::lock_guard<std::mutex> lock(guard);
        copy = state.tip;
        return copy.c_str();
    }
    OptionReturn ShowOptionsDialog(void* parent) override {
        settings(parent);
        return OR_OPTION_UNCHANGED;
    }
    void DataRequired() override {
        auto now = GetTickCount64();
        if (now - lastCheck < 750 || folder.empty()) return;
        lastCheck = now;
        if (GetFileAttributesW((folder + L"profile.bin").c_str()) == INVALID_FILE_ATTRIBUTES) {
            std::lock_guard<std::mutex> lock(guard);
            if (state.tip != setupHint) state = Snapshot{};
            modified = {};
            nextStart = 0;
            return;
        }
        if (now >= nextStart) {
            nextStart = now + 10000;
            if (!launch(false)) {
                std::lock_guard<std::mutex> lock(guard);
                state = Snapshot{};
                state.tip = L"米家环境：启动 HomeAir.exe 失败，请检查安装文件。";
                return;
            }
        }
        auto file = folder + L"readings.txt";
        WIN32_FILE_ATTRIBUTE_DATA attributes{};
        GetFileAttributesExW(file.c_str(), GetFileExInfoStandard, &attributes);
        if (CompareFileTime(&modified, &attributes.ftLastWriteTime) == 0 && state.expires >= std::time(nullptr)) return;
        modified = attributes.ftLastWriteTime;
        auto current = readSnapshot(file);
        std::lock_guard<std::mutex> lock(guard);
        state = std::move(current);
    }
};
}

extern "C" __declspec(dllexport) ITMPlugin* TMPluginGetInstance() {
    static HomeAir instance;
    return &instance;
}
