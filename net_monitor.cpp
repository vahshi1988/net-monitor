// Live network usage monitor: shows current download/upload rate and totals.
// Works on Linux (incl. OpenWrt) and Windows. No external libraries.
//
// Build (Linux):    g++ -std=c++17 -O2 net_monitor.cpp -o net_monitor
// Build (Windows):  g++ -std=c++17 -O2 net_monitor.cpp -o net_monitor.exe -liphlpapi
//                   (MSVC: cl /std:c++17 /EHsc net_monitor.cpp)
//
// Usage:
//   net_monitor              -> sum of all real interfaces
//   net_monitor eth0         -> only that interface (Windows: adapter name, e.g. "Wi-Fi")
//   net_monitor --list       -> list interfaces and their counters

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <map>
#include <string>
#include <thread>

#ifdef _WIN32
  #define WIN32_LEAN_AND_MEAN
  #include <winsock2.h>
  #include <windows.h>
  #include <iphlpapi.h>
  #pragma comment(lib, "iphlpapi.lib")
#else
  #include <fstream>
  #include <sstream>
#endif

struct Counters {
    uint64_t rx = 0;  // bytes received
    uint64_t tx = 0;  // bytes sent
};

using IfaceMap = std::map<std::string, Counters>;

#ifdef _WIN32
// Windows: read per-adapter byte counters from the IP Helper API.
IfaceMap read_counters() {
    IfaceMap out;
    MIB_IF_TABLE2* table = nullptr;
    if (GetIfTable2(&table) != NO_ERROR) return out;

    for (ULONG i = 0; i < table->NumEntries; ++i) {
        const MIB_IF_ROW2& r = table->Table[i];
        // Skip loopback, virtual filter layers (which duplicate real traffic)
        // and adapters that are down.
        if (r.Type == IF_TYPE_SOFTWARE_LOOPBACK) continue;
        if (!r.InterfaceAndOperStatusFlags.HardwareInterface) continue;
        if (r.InterfaceAndOperStatusFlags.FilterInterface) continue;
        if (r.OperStatus != IfOperStatusUp) continue;

        char name[256] = {0};
        WideCharToMultiByte(CP_UTF8, 0, r.Alias, -1, name, sizeof(name) - 1,
                            nullptr, nullptr);
        Counters& c = out[name];
        c.rx += r.InOctets;
        c.tx += r.OutOctets;
    }
    FreeMibTable(table);
    return out;
}
#else
// Linux: parse /proc/net/dev.
// Line format:  "  eth0: rx_bytes rx_packets ... (8 rx fields) tx_bytes ..."
IfaceMap read_counters() {
    IfaceMap out;
    std::ifstream f("/proc/net/dev");
    std::string line;
    std::getline(f, line);  // header 1
    std::getline(f, line);  // header 2
    while (std::getline(f, line)) {
        auto colon = line.find(':');
        if (colon == std::string::npos) continue;

        std::string name = line.substr(0, colon);
        name.erase(0, name.find_first_not_of(' '));
        if (name == "lo") continue;

        std::istringstream ss(line.substr(colon + 1));
        uint64_t v[16] = {0};
        for (int i = 0; i < 16 && (ss >> v[i]); ++i) {}
        out[name] = {v[0], v[8]};
    }
    return out;
}
#endif

// Sum counters of either one interface or all of them.
Counters total(const IfaceMap& m, const std::string& only) {
    Counters t;
    for (const auto& [name, c] : m) {
        if (!only.empty() && name != only) continue;
        t.rx += c.rx;
        t.tx += c.tx;
    }
    return t;
}

// Human-readable byte count: 1536 -> "1.50 KB".
std::string fmt_bytes(double b) {
    const char* units[] = {"B", "KB", "MB", "GB", "TB"};
    int u = 0;
    while (b >= 1024.0 && u < 4) { b /= 1024.0; ++u; }
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%.2f %s", b, units[u]);
    return buf;
}

// Rate in both bytes/s and bits/s (ISPs advertise in Mbps).
std::string fmt_rate(double bytes_per_sec) {
    char buf[64];
    std::snprintf(buf, sizeof(buf), "%10s/s (%7.2f Mbps)",
                  fmt_bytes(bytes_per_sec).c_str(), bytes_per_sec * 8 / 1e6);
    return buf;
}

int main(int argc, char** argv) {
#ifdef _WIN32
    SetConsoleOutputCP(CP_UTF8);
#endif
    std::string only = (argc > 1) ? argv[1] : "";

    if (only == "--list") {
        for (const auto& [name, c] : read_counters())
            std::printf("%-30s  rx %-12s tx %s\n", name.c_str(),
                        fmt_bytes(c.rx).c_str(), fmt_bytes(c.tx).c_str());
        return 0;
    }

    IfaceMap first = read_counters();
    if (!only.empty() && !first.count(only)) {
        std::fprintf(stderr, "Interface '%s' not found. Use --list.\n", only.c_str());
        return 1;
    }

    std::printf("Monitoring %s  (Ctrl+C to stop)\n\n",
                only.empty() ? "all interfaces" : only.c_str());

    using clock = std::chrono::steady_clock;
    Counters start = total(first, only), prev = start;
    auto prev_t = clock::now();

    while (true) {
        std::this_thread::sleep_for(std::chrono::seconds(1));

        Counters now = total(read_counters(), only);
        auto now_t = clock::now();
        double secs = std::chrono::duration<double>(now_t - prev_t).count();

        // If a counter went backwards (adapter reset/reconnected), skip this tick.
        double down = now.rx >= prev.rx ? (now.rx - prev.rx) / secs : 0;
        double up   = now.tx >= prev.tx ? (now.tx - prev.tx) / secs : 0;
        if (now.rx < start.rx || now.tx < start.tx) start = now;

        std::printf("\r  Down: %s   Up: %s   |  Session: ↓ %s  ↑ %s   ",
                    fmt_rate(down).c_str(), fmt_rate(up).c_str(),
                    fmt_bytes(now.rx - start.rx).c_str(),
                    fmt_bytes(now.tx - start.tx).c_str());
        std::fflush(stdout);

        prev = now;
        prev_t = now_t;
    }
}
