/**
 * Simplified Chinese copy for strings the interface looks up indirectly.
 *
 * `zh.ts` keys the copy a component writes inline. The table headers, identity
 * controls, proxy options, appearance choices and sidebar entries are data
 * modules that hand their English labels to `t()` at render time, so their
 * translations live here instead of being appended to the big dictionary.
 *
 * Terms follow `zh.ts`: profile=环境, fingerprint=指纹, proxy=代理,
 * sidecar=后台服务, cookie=Cookie. Product, protocol and engine names stay in
 * Latin letters.
 */
export const ZH_LABELS: Readonly<Record<string, string>> = {
  // Profile table headers
  Platform: "平台",
  "Last launched": "上次启动",
  Launches: "启动次数",
  Created: "创建时间",
  Updated: "更新时间",
  "Profile actions": "环境操作",
  "All profiles": "所有环境",
  Favorites: "收藏",
  Trash: "回收站",

  // Profile editor tabs
  General: "常规",
  Fingerprint: "指纹",
  Startup: "启动",
  Tools: "工具",
  Synchronization: "同步",

  // Appearance settings
  "Match the system": "跟随系统",
  "Follow whatever this computer is set to.": "跟随这台电脑当前的系统设置。",
  Light: "浅色",
  "Always light, whatever the system says.": "始终使用浅色，忽略系统设置。",
  Dark: "深色",
  "Always dark, whatever the system says.": "始终使用深色，忽略系统设置。",
  "Follow the system": "跟随系统",
  "Use the language this computer is set to, and follow it if it changes.":
    "使用这台电脑的系统语言，并在系统语言变化时跟随。",
  English: "英语",
  "Always English, whatever the system says.": "始终使用英语，忽略系统设置。",

  // Fingerprint surfaces
  Browser: "浏览器",
  Navigator: "导航器",
  Screen: "屏幕",
  Locale: "区域",
  Canvas: "Canvas",
  Audio: "音频",
  WebGL: "WebGL",
  Geolocation: "地理位置",
  "Media devices": "媒体设备",
  Ports: "端口",
  "Report the real addresses": "上报真实地址",
  "Disable non-proxied UDP": "禁用非代理 UDP",
  "Block WebRTC": "阻止 WebRTC",
  "Ask each time": "每次询问",
  "Always allow": "始终允许",
  "Always block": "始终阻止",

  // Masking modes
  "Use the host value reported by Chromium without masking this surface.":
    "使用 Chromium 上报的主机真实值，不对该表面做伪装。",
  Masked: "伪装",
  "Use a curated sidecar-provided value for this surface.": "使用后台服务提供的、经整理的值。",
  "Use a saved override for this surface.": "使用已保存的覆盖值。",
  "Use the host value reported by Chromium without injecting noise.": "使用 Chromium 上报的主机真实值，不注入噪声。",
  Noise: "噪声",
  "Use deterministic sidecar noise for this rendering surface.": "对该渲染表面使用后台服务的确定性噪声。",
  "Let Chromium report the host position when a site is granted the permission.":
    "网站获得授权时，让 Chromium 上报主机真实位置。",
  "Report a saved fixed position for this profile.": "上报为该环境保存的固定位置。",

  // Identity fields
  "User agent": "用户代理（UA）",
  "The Chromium user-agent string exposed to sites.": "暴露给网站的 Chromium 用户代理字符串。",
  "Client hints platform": "客户端提示平台",
  "Optional Sec-CH-UA platform value.": "可选的 Sec-CH-UA 平台值。",
  "Client hints platform version": "客户端提示平台版本",
  "Optional Sec-CH-UA platform version value.": "可选的 Sec-CH-UA 平台版本值。",
  "Client hints architecture": "客户端提示架构",
  "Optional Sec-CH-UA architecture value.": "可选的 Sec-CH-UA 架构值。",
  "Client hints bitness": "客户端提示位宽",
  "Optional Sec-CH-UA bitness value.": "可选的 Sec-CH-UA 位宽值。",
  "Client hints model": "客户端提示机型",
  "Optional mobile model value; usually blank for desktop profiles.": "可选的移动端机型值；桌面环境通常留空。",
  "Client hints mobile": "客户端提示移动端",
  "Whether Chromium Client Hints should report a mobile device.": "Chromium 客户端提示是否上报为移动设备。",
  "Navigator platform": "导航器平台",
  "The value exposed through navigator.platform.": "通过 navigator.platform 暴露的值。",
  "Hardware concurrency": "硬件并发数",
  "CPU core count exposed through navigator.hardwareConcurrency.":
    "通过 navigator.hardwareConcurrency 暴露的 CPU 核心数。",
  "Device memory": "设备内存",
  "Approximate memory in GiB exposed through navigator.deviceMemory.":
    "通过 navigator.deviceMemory 暴露的近似内存（GiB）。",
  "UA platform": "UA 平台",
  "The User-Agent Client Hints platform paired with navigator values.": "与导航器值配对的 User-Agent 客户端提示平台。",
  "UA platform version": "UA 平台版本",
  "Optional platform version paired with navigator values.": "与导航器值配对的可选平台版本。",
  "UA architecture": "UA 架构",
  "The architecture paired with navigator values.": "与导航器值配对的架构。",
  "UA mobile": "UA 移动端",
  "Whether navigator/User-Agent Client Hints should describe a mobile device.":
    "导航器/User-Agent 客户端提示是否描述为移动设备。",
  "Screen width": "屏幕宽度",
  "Total screen width in CSS pixels.": "屏幕总宽度（CSS 像素）。",
  "Screen height": "屏幕高度",
  "Total screen height in CSS pixels.": "屏幕总高度（CSS 像素）。",
  "Viewport width": "视口宽度",
  "Viewport width applied at launch.": "启动时应用的视口宽度。",
  "Viewport height": "视口高度",
  "Viewport height applied at launch.": "启动时应用的视口高度。",
  "Color depth": "色深",
  "screen.colorDepth value.": "screen.colorDepth 的值。",
  "Pixel ratio": "像素比",
  "devicePixelRatio value.": "devicePixelRatio 的值。",
  "Primary BCP 47 language tag, such as en-US.": "主 BCP 47 语言标签，例如 en-US。",
  Languages: "语言列表",
  "Comma-separated BCP 47 language tags, in navigator.languages order.":
    "逗号分隔的 BCP 47 语言标签，按 navigator.languages 顺序排列。",
  "Timezone ID": "时区 ID",
  "IANA timezone identifier such as Europe/Berlin, or UTC.": "IANA 时区标识，例如 Europe/Berlin，或 UTC。",
  "Canvas noise seed": "Canvas 噪声种子",
  "Deterministic canvas noise seed.": "Canvas 的确定性噪声种子。",
  "Audio noise seed": "音频噪声种子",
  "Deterministic audio noise seed.": "音频的确定性噪声种子。",
  "WebGL vendor": "WebGL 厂商",
  "WebGL vendor string.": "WebGL 厂商字符串。",
  "WebGL renderer": "WebGL 渲染器",
  "WebGL renderer string.": "WebGL 渲染器字符串。",
  "WebGL noise seed": "WebGL 噪声种子",
  "Optional deterministic WebGL noise seed.": "可选的 WebGL 确定性噪声种子。",
  "WebRTC policy": "WebRTC 策略",
  "Network exposure policy for WebRTC candidates.": "WebRTC 候选地址的网络暴露策略。",
  "Geolocation permission": "地理位置权限",
  "What Chromium answers when a site asks for the position.": "网站请求位置时 Chromium 的应答方式。",
  Latitude: "纬度",
  "Reported latitude in decimal degrees, rounded to six places.": "上报的纬度（十进制度，保留六位）。",
  Longitude: "经度",
  "Reported longitude in decimal degrees, rounded to six places.": "上报的经度（十进制度，保留六位）。",
  Accuracy: "精度",
  "Reported accuracy radius in metres.": "上报的精度半径（米）。",
  Altitude: "海拔",
  "Optional reported altitude in metres; blank reports no altitude.": "可选的上报海拔（米）；留空表示不上报海拔。",
  "Media devices noise seed": "媒体设备噪声种子",
  "Deterministic seed for masked media device labels and ids.": "用于伪装媒体设备名称与 ID 的确定性种子。",
  "Video inputs": "摄像头数量",
  "Number of cameras enumerated by mediaDevices.": "mediaDevices 枚举出的摄像头数量。",
  "Audio inputs": "麦克风数量",
  "Number of microphones enumerated by mediaDevices.": "mediaDevices 枚举出的麦克风数量。",
  "Audio outputs": "扬声器数量",
  "Number of speakers enumerated by mediaDevices.": "mediaDevices 枚举出的扬声器数量。",
  "Allowed ports": "允许的端口",
  "Comma-separated localhost ports pages may still reach, at most 50 entries.":
    "页面仍可访问的本机端口，逗号分隔，最多 50 项。",

  // Identity validation messages
  "Client hints mobile must be true or false.": "客户端提示移动端必须为 true 或 false。",
  "WebRTC policy must be real when WebRTC mode is real.": "WebRTC 模式为真实时，WebRTC 策略必须为真实。",
  "Languages must be a non-empty comma-separated list without blank entries.":
    "语言列表必须是非空的逗号分隔列表，且不能有空项。",
  "Languages supports at most 8 entries.": "语言列表最多支持 8 项。",
  "Languages must contain only valid BCP 47 language tags.": "语言列表只能包含有效的 BCP 47 语言标签。",
  "Timezone ID must be UTC or an IANA timezone such as Europe/Berlin.":
    "时区 ID 必须是 UTC 或 IANA 时区（如 Europe/Berlin）。",
  "WebRTC policy must be real, disable non-proxied UDP, or block.": "WebRTC 策略必须为真实、禁用非代理 UDP 或阻止。",
  "Geolocation permission must be prompt, allow, or block.": "地理位置权限必须为询问、允许或阻止。",
  "Allowed ports must be a comma-separated list without blank entries.": "允许的端口必须是非空的逗号分隔列表。",
  "Allowed ports must be whole numbers between 1 and 65535.": "允许的端口必须是 1 到 65535 之间的整数。",

  // Proxy protocols
  "Use one fixed HTTP proxy server.": "使用一个固定的 HTTP 代理服务器。",
  "Use one fixed HTTPS proxy server.": "使用一个固定的 HTTPS 代理服务器。",
  "Use one fixed SOCKS4 proxy server.": "使用一个固定的 SOCKS4 代理服务器。",
  "Use one fixed SOCKS5 proxy server.": "使用一个固定的 SOCKS5 代理服务器。",

  // Proxy check targets
  "Cloudflare trace": "Cloudflare 追踪",
  "AWS checkip": "AWS 出口 IP 检查",
  "WebRTC leak test": "WebRTC 泄漏检测",

  // Empty profile lists
  "No profiles yet. Create one to get started.": "还没有环境。新建一个开始使用吧。",
  "No favorites yet. Star a profile to keep it here.": "还没有收藏。给环境加星标即可固定在这里。",
  "No profile is running right now.": "当前没有正在运行的环境。",
  "The trash is empty.": "回收站是空的。",

  // Proxy validation messages
  "Proxy protocol must be HTTP, HTTPS, SOCKS4, or SOCKS5.": "代理协议必须是 HTTP、HTTPS、SOCKS4 或 SOCKS5。",
  "Proxy credentials contain invalid percent encoding.": "代理凭据包含无效的百分号编码。",
  "Proxy host must be a valid host name or IP address.": "代理主机必须是有效的主机名或 IP 地址。",
  "Proxy host must be a valid IPv6 address inside brackets.": "代理主机必须是方括号内的有效 IPv6 地址。",
  "Proxy host must be a valid host name or IP address. Put IPv6 addresses in brackets.":
    "代理主机必须是有效的主机名或 IP 地址。IPv6 地址请放在方括号内。",
  "Proxy host is too long.": "代理主机过长。",
  "Saved proxy mode is unsupported; choose Direct or Fixed server before checking or saving.":
    "已保存的代理模式不受支持；请先选择直连或固定服务器，再检查或保存。",

  // Accessible column headers and counted sidebar labels
  Select: "选择",
  Actions: "操作",
  "{label}, {count} profile": "{label}，{count} 个环境",
  "{label}, {count} profiles": "{label}，{count} 个环境",
};
