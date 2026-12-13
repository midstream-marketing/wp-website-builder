<?php
/**
 * Set the AEO/GEO options that the permanent mu-plugin site-plugins/wpu-aeo.php reads: the text served at /llms.txt
 * and which AI crawlers robots.txt blocks. Prints the previous values for rollback.
 *
 *   powershell -File scripts/raeo.ps1 llms sites/<slug>/aeo/llms.txt          dry run
 *   powershell -File scripts/raeo.ps1 llms sites/<slug>/aeo/llms.txt apply    store it
 *   powershell -File scripts/raeo.ps1 bots search-only [apply]                 presets: allow-all, search-only, block-all
 *   powershell -File scripts/raeo.ps1 bots GPTBot,CCBot [apply]                or exact names from the fixed list
 *   powershell -File scripts/raeo.ps1 restore <rollback.json> apply           put the previous values back
 *
 * Arguments as passed by scripts/raeo.ps1: llms_b64=<base64 text> | llms_off | bots=<preset or names> |
 * restore_b64=<base64 json>, and apply. Nothing changes without apply.
 *
 * Only two options are ever written: wpu_aeo_llms (UTF-8 text, at most 200 KB, no [[CONFIRM]] markers) and
 * wpu_aeo_bots (a list of names from the fixed list). A restored value goes through exactly the same checks as a new
 * one. The text is kept as written - it is Markdown, served as text/plain with nosniff, so tags are harmless there and
 * stripping them would damage links such as <https://...>; the dry run shows its SHA-256 and first and last lines.
 * The output ends with BEFORE_JSON {...} - the wrapper saves it.
 */
defined( 'ABSPATH' ) || exit;

$args    = (array) ( $argv ?? array() );
$apply   = in_array( 'apply', $args, true );
$want    = array();
$restore = false;

// The crawler list lives in the mu-plugin; this script must work before it is installed too. Keep the two lists the
// same (the fallback below is a copy of wpu_aeo_known_bots()).
$known = function_exists( 'wpu_aeo_known_bots' ) ? wpu_aeo_known_bots() : array(
	'OAI-SearchBot' => 'answers', 'ChatGPT-User' => 'answers', 'Claude-SearchBot' => 'answers', 'Claude-User' => 'answers',
	'PerplexityBot' => 'answers', 'Perplexity-User' => 'answers', 'GPTBot' => 'training', 'ClaudeBot' => 'training',
	'Google-Extended' => 'training', 'Applebot-Extended' => 'training', 'CCBot' => 'training', 'Bytespider' => 'training',
	'meta-externalagent' => 'training',
);

/** The llms.txt text checked, or a sentence saying why not. null (not served) is allowed. */
$check_llms = function ( $text ) {
	if ( null === $text ) {
		return array( true, null );
	}
	if ( ! is_string( $text ) || ( function_exists( 'mb_check_encoding' ) ? ! mb_check_encoding( $text, 'UTF-8' ) : ! seems_utf8( $text ) ) ) {
		return array( false, 'llms.txt must be UTF-8 text.' );
	}
	$text = trim( str_replace( "\r\n", "\n", $text ) );
	if ( '' === $text || strlen( $text ) > 200 * KB_IN_BYTES ) {
		return array( false, 'llms.txt must be between 1 byte and 200 KB of text.' );
	}
	if ( false !== strpos( $text, '[[CONFIRM' ) ) {
		return array( false, "The llms.txt draft still has [[CONFIRM]] markers. Replace them with the client's own facts first." );
	}
	return array( true, $text . "\n" );
};

/** The blocked-crawler list checked against the fixed list, or a sentence. null (none blocked) is allowed. */
$check_bots = function ( $names ) use ( $known ) {
	if ( null === $names || array() === $names ) {
		return array( true, null );
	}
	if ( ! is_array( $names ) || array_filter( $names, function ( $n ) {
		return ! is_string( $n );
	} ) ) {
		return array( false, 'The crawler list must be a list of names.' );
	}
	$names   = array_values( array_unique( array_map( 'trim', $names ) ) );
	$unknown = array_diff( $names, array_keys( $known ) );
	if ( $unknown ) {
		return array( false, 'Unknown crawler names (unknown: ' . implode( ', ', $unknown ) . '). Known: ' . implode( ', ', array_keys( $known ) ) . '.' );
	}
	return array( true, $names );
};

foreach ( $args as $a ) {
	$a = (string) $a;
	if ( 0 === strpos( $a, 'llms_b64=' ) ) {
		$text = base64_decode( substr( $a, 9 ), true );
		list( $ok, $val ) = $check_llms( false === $text ? 1 : $text );
		if ( ! $ok || null === $val ) {
			exit( ( $ok ? 'llms_b64 is empty.' : $val ) . "\n" );
		}
		$want['wpu_aeo_llms'] = $val;
	} elseif ( 'llms_off' === $a ) {
		$want['wpu_aeo_llms'] = null;
	} elseif ( 0 === strpos( $a, 'bots=' ) ) {
		$spec = trim( substr( $a, 5 ) );
		if ( 'allow-all' === $spec ) {
			$names = null;
		} elseif ( 'search-only' === $spec ) {
			$names = array_keys( array_filter( $known, function ( $kind ) {
				return 'training' === $kind;
			} ) );
		} elseif ( 'block-all' === $spec ) {
			$names = array_keys( $known );
		} else {
			$names = array_values( array_filter( explode( ',', $spec ), 'strlen' ) );
			if ( ! $names ) {
				exit( 'bots= takes allow-all, search-only, block-all or names from: ' . implode( ', ', array_keys( $known ) ) . "\n" );
			}
		}
		list( $ok, $val ) = $check_bots( $names );
		if ( ! $ok ) {
			exit( 'bots=: ' . $val . "\n" );
		}
		$want['wpu_aeo_bots'] = $val;
	} elseif ( 0 === strpos( $a, 'restore_b64=' ) ) {
		$data = json_decode( (string) base64_decode( substr( $a, 12 ), true ), true );
		if ( ! is_array( $data ) ) {
			exit( "restore_b64 must be base64 of a rollback JSON object.\n" );
		}
		// The same checks as new values: a rollback file is a local file that anything could have edited.
		if ( array_key_exists( 'wpu_aeo_llms', $data ) ) {
			list( $ok, $val ) = $check_llms( $data['wpu_aeo_llms'] );
			if ( ! $ok ) {
				exit( 'restore: ' . $val . "\n" );
			}
			$want['wpu_aeo_llms'] = $val;
		}
		if ( array_key_exists( 'wpu_aeo_bots', $data ) ) {
			list( $ok, $val ) = $check_bots( $data['wpu_aeo_bots'] );
			if ( ! $ok ) {
				exit( 'restore: ' . $val . "\n" );
			}
			$want['wpu_aeo_bots'] = $val;
		}
		$restore = true;
	}
}

if ( ! $want ) {
	exit( "Nothing to do: give llms_b64=..., llms_off, bots=... or restore_b64=...\n" );
}
echo $restore ? "RESTORE previous values\n" : '';

$show = function ( $v ) {
	if ( ! is_string( $v ) ) {
		return wp_json_encode( $v );
	}
	$lines = array_values( array_filter( explode( "\n", $v ), 'strlen' ) );
	return strlen( $v ) . ' bytes, sha256 ' . substr( hash( 'sha256', $v ), 0, 16 ) . ', first line "' . mb_substr( (string) reset( $lines ), 0, 70 ) . '", last line "' . mb_substr( (string) end( $lines ), 0, 70 ) . '"';
};

$before  = array();
$changes = 0;
foreach ( $want as $opt => $val ) {
	$cur            = get_option( $opt, null );
	$before[ $opt ] = $cur;
	$same           = wp_json_encode( $cur ) === wp_json_encode( $val );
	printf( "  %s %-14s %s%s\n", $same ? '=' : '~', $opt, $show( $cur ), $same ? '' : "\n                   -> " . $show( $val ) ); // wpsec:ignore - plain-text report returned to the member's terminal through the bridge, never rendered as HTML.
	if ( $same ) {
		continue;
	}
	$changes++;
	if ( $apply ) {
		if ( null === $val ) {
			delete_option( $opt );
		} else {
			update_option( $opt, $val, false );
		}
	}
}

if ( $apply && $changes ) {
	do_action( 'litespeed_purge_all' ); // a page cache may hold an old /llms.txt 404 or robots.txt
	if ( function_exists( 'rocket_clean_domain' ) ) {
		rocket_clean_domain();
	}
}
if ( ! function_exists( 'wpu_aeo_llms_txt' ) ) {
	echo "\nNOTE: the wpu-aeo mu-plugin is not installed yet - these values do nothing until it is:\n"
		. "  rfile.ps1 put \"<plugin>/site-plugins/wpu-aeo.php\" mu-plugins/wpu-aeo.php\n";
}
if ( isset( $want['wpu_aeo_llms'] ) && file_exists( ABSPATH . 'llms.txt' ) ) {
	echo "NOTE: a real llms.txt file is in the site's root (often Yoast SEO's); the web server serves that file, not this text.\n";
}
if ( array_key_exists( 'wpu_aeo_bots', $want ) && file_exists( ABSPATH . 'robots.txt' ) ) {
	echo "NOTE: a real robots.txt file is in the site's root; WordPress's robots.txt (and these rules) is not served. Edit that file instead.\n";
}

printf( "\n%d change(s).%s\n", $changes, $apply ? ' APPLIED.' : " (dry run - add 'apply')" ); // wpsec:ignore - plain-text report returned to the member's terminal through the bridge, never rendered as HTML.
echo 'BEFORE_JSON ' . wp_json_encode( $before ) . "\n";
