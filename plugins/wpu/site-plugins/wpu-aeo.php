<?php
/**
 * Plugin Name: WPU AEO
 * Description: Answer-engine and generative-engine optimisation (AEO/GEO) helpers written by WP Ultimate Build:
 *              serves /llms.txt from a stored text, and adds AI-crawler rules to WordPress's robots.txt.
 *              Permanent and tiny: it stays after the WPU Bridge is removed. Install as an mu-plugin.
 * Version:     1.0.0
 * Author:      Midstream Marketing
 *
 * Why a separate file: the bridge expires and deletes itself, but llms.txt and the crawler rules have to keep
 * working. Both are set with php/aeo-apply.php (scripts/raeo.ps1), which keeps a rollback of what was there.
 *
 * It never takes over what something else already serves:
 *   - /llms.txt is answered only when WordPress would otherwise answer 404 there. A real llms.txt file in the site's
 *     root (Yoast SEO writes one) is served by the web server and never reaches WordPress; an SEO plugin that answers
 *     /llms.txt itself (Rank Math) does so before this runs.
 *   - The crawler rules are added to the robots.txt WordPress generates. A real robots.txt file in the site's root
 *     wins; php/aeo-info.php reports it so the member edits that file instead.
 *
 * Safety: both options are written only by an administrator (through the bridge). The text is printed as
 * text/plain with nosniff, never as HTML; the crawler list holds only names from the fixed list below.
 */

defined( 'ABSPATH' ) || exit;

/**
 * The AI crawlers this file knows, by the name they use in robots.txt, and what each one is for.
 * "answers": fetches pages to answer a question or cite them now (blocking it hides the site from that AI's answers).
 * "training": collects pages to train models (blocking it does not remove the site from AI answers).
 */
function wpu_aeo_known_bots() {
	return array(
		'OAI-SearchBot'      => 'answers',  // ChatGPT search results
		'ChatGPT-User'       => 'answers',  // ChatGPT fetching a page a person asked about
		'Claude-SearchBot'   => 'answers',  // Claude search
		'Claude-User'        => 'answers',  // Claude fetching a page a person asked about
		'PerplexityBot'      => 'answers',  // Perplexity search
		'Perplexity-User'    => 'answers',  // Perplexity fetching a page a person asked about
		'GPTBot'             => 'training', // OpenAI model training
		'ClaudeBot'          => 'training', // Anthropic model training
		'Google-Extended'    => 'training', // Gemini / Vertex training (Google Search and AI Overviews are Googlebot)
		'Applebot-Extended'  => 'training', // Apple Intelligence training
		'CCBot'              => 'training', // Common Crawl, used by many model trainers
		'Bytespider'         => 'training', // ByteDance
		'meta-externalagent' => 'training', // Meta AI training
	);
}

/** The blocked crawlers, as stored: only names from the fixed list. */
function wpu_aeo_blocked_bots() {
	$stored = get_option( 'wpu_aeo_bots', array() );
	$stored = is_array( $stored ) ? array_filter( $stored, 'is_string' ) : array();
	return array_values( array_intersect( array_keys( wpu_aeo_known_bots() ), $stored ) );
}

/** Answers /llms.txt with the stored text, but only where WordPress would otherwise answer 404. */
add_action( 'template_redirect', 'wpu_aeo_llms_txt', 0 );

function wpu_aeo_llms_txt() {
	if ( ! is_404() ) {
		return;
	}
	$path = (string) wp_parse_url( isset( $_SERVER['REQUEST_URI'] ) ? wp_unslash( $_SERVER['REQUEST_URI'] ) : '', PHP_URL_PATH ); // phpcs:ignore WordPress.Security.ValidatedSanitizedInput.InputNotSanitized -- only compared below
	$home = (string) wp_parse_url( home_url( '/' ), PHP_URL_PATH );
	if ( rtrim( $home, '/' ) . '/llms.txt' !== $path ) {
		return;
	}
	$text = get_option( 'wpu_aeo_llms', '' );
	if ( ! is_string( $text ) || '' === trim( $text ) ) {
		return;
	}
	status_header( 200 );
	// Public text: a CDN or page cache may keep it for an hour, so crawlers do not start WordPress on every request.
	header( 'Cache-Control: public, max-age=3600' );
	header( 'Content-Type: text/plain; charset=utf-8' );
	header( 'X-Content-Type-Options: nosniff' );
	header( 'X-Robots-Tag: noindex' );
	echo $text; // phpcs:ignore WordPress.Security.EscapeOutput.OutputNotEscaped -- served as text/plain with nosniff (never parsed as HTML); written only by an administrator through aeo-apply.php.
	exit;
}

/** Adds a Disallow group for each blocked AI crawler to the robots.txt WordPress generates. */
add_filter( 'robots_txt', 'wpu_aeo_robots_txt', 20, 2 );

function wpu_aeo_robots_txt( $output, $public ) {
	$blocked = wpu_aeo_blocked_bots();
	if ( ! $public || ! $blocked ) {
		return $output; // a site that discourages all search engines already says Disallow: / to everyone
	}
	$lines = array( '', '# AI crawlers (WP Ultimate Build, wpu-aeo)' );
	foreach ( $blocked as $bot ) {
		$lines[] = 'User-agent: ' . $bot;
		$lines[] = 'Disallow: /';
		$lines[] = '';
	}
	return rtrim( (string) $output ) . "\n" . implode( "\n", $lines );
}
