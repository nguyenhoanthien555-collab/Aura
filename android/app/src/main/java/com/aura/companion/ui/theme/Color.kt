package com.aura.companion.ui.theme

import androidx.compose.ui.graphics.Color

/**
 * Yuna Crystal Editorial Design System — Adaptive Japanese PRISMA Palette Tokens.
 *
 * Light Mode ("Shiori / Kagami Morning Mist"):
 *   Airy Lavender Mist Silk (#F6F3FA), Pure Frosted Paper (#FFFFFF),
 *   Amethyst Wisteria (#8E70CE), Cerulean Mirror Sky (#689CD0), Soft Sakura Rose (#D28CB4),
 *   Deep Ink Plum (#2B2635) & Heather Slate (#766D84).
 *
 * Dark Mode ("Aetheria Midnight Observatory"):
 *   Midnight Aetheria Indigo (#1E1B29), Velvet Dusk Panel (#282436),
 *   Luminous Moonlit Lavender (#B79EEB), Starlight Sky (#8AB3DA), Moonlit Sakura (#D99BBE),
 *   Pearl Mist (#F2EEF9) & Lavender Ash (#A79FB5).
 */
val PrismaLightBg = Color(0xFFF6F3FA)
val PrismaLightSurface = Color(0xFFFFFFFF)
val PrismaLightSurfaceLow = Color(0xFFF9F7FC)
val PrismaLightElevated = Color(0xFFF0ECF6)
val PrismaLightSurfaceHigh = Color(0xFFEAE4F4)
val PrismaLightSurfaceHighest = Color(0xFFE2DAEE)
val PrismaLightPrimary = Color(0xFF8E70CE)
val PrismaLightPrimaryContainer = Color(0xFFEDE6FA)
val PrismaLightOnPrimaryContainer = Color(0xFF4C3680)
val PrismaLightSecondary = Color(0xFF689CD0)
val PrismaLightSecondaryContainer = Color(0xFFE4F0FA)
val PrismaLightOnSecondaryContainer = Color(0xFF264D73)
val PrismaLightAccent = Color(0xFFD28CB4)
val PrismaLightText = Color(0xFF2B2635)
val PrismaLightTextMuted = Color(0xFF766D84)
val PrismaLightBorder = Color(0xFFE6DFEF)
val PrismaLightBorderStrong = Color(0xFFD4C9E4)
val PrismaLightHealthy = Color(0xFF4FA882)
val PrismaLightHealthyContainer = Color(0xFFE1F4EC)
val PrismaLightOnHealthyContainer = Color(0xFF1B573D)
val PrismaLightWarn = Color(0xFFC88C32)
val PrismaLightError = Color(0xFFD86E87)
val PrismaLightErrorContainer = Color(0xFFFCE8ED)
val PrismaLightOnErrorContainer = Color(0xFF7D263C)

val PrismaDarkBg = Color(0xFF1E1B29)
val PrismaDarkSurface = Color(0xFF282436)
val PrismaDarkSurfaceLowest = Color(0xFF171420)
val PrismaDarkSurfaceLow = Color(0xFF231F30)
val PrismaDarkElevated = Color(0xFF342F45)
val PrismaDarkSurfaceHigh = Color(0xFF39344C)
val PrismaDarkSurfaceHighest = Color(0xFF433D58)
val PrismaDarkPrimary = Color(0xFFB79EEB)
val PrismaDarkOnPrimary = Color(0xFF1E1633)
val PrismaDarkPrimaryContainer = Color(0xFF392F56)
val PrismaDarkOnPrimaryContainer = Color(0xFFEAE1FC)
val PrismaDarkSecondary = Color(0xFF8AB3DA)
val PrismaDarkOnSecondary = Color(0xFF102438)
val PrismaDarkSecondaryContainer = Color(0xFF25374B)
val PrismaDarkOnSecondaryContainer = Color(0xFFD7E8F7)
val PrismaDarkAccent = Color(0xFFD99BBE)
val PrismaDarkText = Color(0xFFF2EEF9)
val PrismaDarkTextMuted = Color(0xFFA79FB5)
val PrismaDarkBorder = Color(0xFF3D374D)
val PrismaDarkBorderStrong = Color(0xFF534B67)
val PrismaDarkHealthy = Color(0xFF7AD0A7)
val PrismaDarkOnHealthy = Color(0xFF0E2E20)
val PrismaDarkHealthyContainer = Color(0xFF1D3E30)
val PrismaDarkOnHealthyContainer = Color(0xFFD4F5E5)
val PrismaDarkWarn = Color(0xFFEBC17B)
val PrismaDarkError = Color(0xFFE5859B)
val PrismaDarkOnError = Color(0xFF3B121D)
val PrismaDarkErrorContainer = Color(0xFF4A222E)
val PrismaDarkOnErrorContainer = Color(0xFFFCDCE4)

// Semantic aliases preserved for compatibility across older modules
val YunaTerracotta = PrismaLightPrimary
val YunaTerracottaSoft = PrismaDarkPrimary
val YunaTerracottaWash = Color(0x248E70CE)
val YunaSlateTeal = PrismaLightSecondary
val YunaSlateTealSoft = PrismaDarkSecondary
val YunaSage = PrismaLightHealthy
val YunaSageSoft = PrismaDarkHealthy
val YunaAmber = PrismaLightWarn
val YunaAmberSoft = PrismaDarkWarn
val YunaSakura = PrismaLightAccent
val YunaSakuraSoft = PrismaDarkAccent

val AuraNeonCyan = PrismaDarkSecondary
val AuraNeonPink = PrismaDarkAccent

val ClaudeCream = PrismaLightBg
val ClaudeDarkObsidian = PrismaDarkBg
val ClaudeSurface = PrismaDarkSurface
val ClaudeSurfaceAlt = PrismaDarkElevated
val ClaudeBorder = PrismaDarkBorder
val ClaudeTerracotta = PrismaDarkPrimary
val ClaudeTerracottaTint = Color(0x2EB79EEB)
val ClaudeAmber = PrismaDarkWarn
val ClaudeSage = PrismaDarkHealthy
val ClaudeTextPrimary = PrismaDarkText
val ClaudeTextSecondary = PrismaDarkTextMuted
val ClaudeTextMuted = Color(0xFF857D96)

val TeBlack = PrismaDarkSurfaceLowest
val TePanel = PrismaDarkSurface
val TePanelAlt = PrismaDarkElevated
val TeWell = PrismaDarkBg
val TeBevelLight = PrismaDarkBorderStrong
val TeBevelDark = PrismaDarkBorder
val TeOrange = PrismaDarkPrimary
val TeAmber = PrismaDarkWarn
val TeAcidLime = PrismaDarkHealthy
val TeCyan = PrismaDarkSecondary
val TeLcdBg = PrismaDarkSurface
val TeLcdFg = PrismaDarkText
val TeLcdDim = PrismaDarkTextMuted
val TeWhite = PrismaDarkText
val TeAsh = PrismaDarkTextMuted
val TeDarkAsh = Color(0xFF857D96)
