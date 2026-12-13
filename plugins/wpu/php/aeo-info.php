<?php
/**
 * READ ONLY. What a site has for answer engines and AI search (AEO/GEO):
 *
 *   powershell -File scripts/raeo.ps1 info
 *
 * The SEO plugin and whether it serves llms.txt itself, real llms.txt / robots.txt files in the site's root (they
 * win over anything WordPress serves), the wpu-aeo mu-plugin and its stored values, and whether search engines are
 * discouraged. Changes nothing.
 */
defined( 'ABSPATH' ) || exit;

$seo = 'none';
if ( class_exists( 'RankMath' ) || defined( 'RANK_MATH_VERSION' ) ) {
	$seo = 'rankmath ' . ( defined( 'RANK_MATH_VERSION' ) ? RANK_MATH_VERSION : '' );
} elseif ( defined( 'WPSEO_VERSION' ) ) {
	$seo = 'yoast ' . WPSEO_VERSION;
} elseif ( defined( 'AIOSEO_VERSION' ) ) {
	$seo = 'aioseo ' . AIOSEO_VERSION;
} elseif ( defined( 'SEOPRESS_VERSION' ) ) {
	$seo = 'seopress ' . SEOPRESS_VERSION;
}

// Yoast keeps its llms.txt switch in the wpseo option; Rank Math lists its active modules. These names are a hint
// only (they may change between versions): audit/aeo.mjs checks what /llms.txt really serves.
$wpseo       = get_option( 'wpseo', array() );
$yoast_llms  = is_array( $wpseo ) && ! empty( $wpseo['enable_llms_txt'] );
$rm_modules  = get_option( 'rank_math_modules', array() );
$rm_llms     = is_array( $rm_modules ) && in_array( 'llms-txt', $rm_modules, true );
$llms_text   = get_option( 'wpu_aeo_llms', '' );
$bots        = get_option( 'wpu_aeo_bots', array() );

$rows = array(
	'seo_plugin'                => trim( $seo ),
	'seo_plugin_llms_txt'       => $yoast_llms ? 'Yoast llms.txt is on' : ( $rm_llms ? 'Rank Math llms.txt module is on' : 'off or not found' ),
	'llms_txt_file_in_root'     => file_exists( ABSPATH . 'llms.txt' ) ? 'yes (' . filesize( ABSPATH . 'llms.txt' ) . ' bytes) - served by the web server' : 'no',
	'robots_txt_file_in_root'   => file_exists( ABSPATH . 'robots.txt' ) ? 'yes - WordPress robots.txt rules are NOT served' : 'no (WordPress generates robots.txt)',
	'wpu_aeo_mu_plugin'         => function_exists( 'wpu_aeo_llms_txt' ) ? 'installed' : 'not installed',
	'wpu_aeo_llms'              => is_string( $llms_text ) && '' !== $llms_text ? strlen( $llms_text ) . ' bytes stored' : 'none',
	'wpu_aeo_bots_blocked'      => is_array( $bots ) && $bots ? implode( ', ', $bots ) : 'none',
	'search_engines_discouraged' => '0' === (string) get_option( 'blog_public' ) ? 'YES - every crawler is told Disallow: /' : 'no',
	'home'                      => home_url( '/' ),
);
foreach ( $rows as $k => $v ) {
	printf( "%-28s %s\n", $k, $v ); // wpsec:ignore - plain-text report returned to the member's terminal through the bridge, never rendered as HTML.
}
