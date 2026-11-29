//! Display ordering only: do not change the database/rotation track order.
use crate::db::LibraryTrack;

fn script_group(artist: &str) -> u8 {
    match artist.chars().find(|c| c.is_alphabetic()) {
        Some(c)
            if c.is_ascii_alphabetic()
                || matches!(c, '\u{00c0}'..='\u{024f}' | '\u{1e00}'..='\u{1eff}') =>
        {
            0 // Latin, including common accented artist names.
        }
        Some('\u{0400}'..='\u{052f}') => 1, // Cyrillic.
        Some(_) => 2,
        None => 3,
    }
}

fn text_key(value: &str) -> Vec<u32> {
    value
        .trim()
        .trim_start_matches(|c: char| !c.is_alphanumeric())
        .to_lowercase()
        .chars()
        // Put Russian ё immediately after е, rather than after я in Unicode.
        .map(|c| match c {
            'ё' => ('е' as u32) * 2 + 1,
            _ => (c as u32) * 2,
        })
        .collect()
}

pub(super) fn sort(tracks: &mut [LibraryTrack]) {
    // Cached keys avoid repeatedly allocating/lowercasing during comparisons.
    // The ID is a deterministic final tie-breaker for stable pagination.
    tracks.sort_by_cached_key(|item| {
        (
            script_group(&item.track.artist),
            text_key(&item.track.artist),
            text_key(&item.track.title),
            item.track.id.clone(),
        )
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::Track;

    fn item(id: u8, artist: &str, title: &str) -> LibraryTrack {
        LibraryTrack {
            track: Track {
                id: format!("{id:064x}"),
                artist: artist.into(),
                title: title.into(),
                album: String::new(),
                art: "/covers/fallback.svg".into(),
                duration: 30.,
                path: format!("library/{id}.mp3"),
            },
            playlists: vec![],
        }
    }

    #[test]
    fn latin_artists_precede_cyrillic_and_other_names() {
        let mut tracks = vec![
            item(1, "Яркий", "Song"),
            item(2, "zebra", "Song"),
            item(3, "東京", "Song"),
            item(4, "Beta", "Song"),
            item(5, "alpha", "Song"),
            item(6, "Альфа", "Song"),
            item(7, "Élan", "Song"),
            item(8, "123", "Song"),
        ];
        sort(&mut tracks);
        assert_eq!(
            tracks
                .iter()
                .map(|t| t.track.artist.as_str())
                .collect::<Vec<_>>(),
            [
                "alpha",
                "Beta",
                "zebra",
                "Élan",
                "Альфа",
                "Яркий",
                "東京",
                "123"
            ]
        );
    }

    #[test]
    fn russian_names_ignore_case_and_place_yo_after_e() {
        let mut tracks = vec![
            item(1, "якорь", "Song"),
            item(2, "Ёлка", "Song"),
            item(3, "Жук", "Song"),
            item(4, "Ель", "Song"),
            item(5, "ёж", "Song"),
            item(6, "еж", "Song"),
            item(7, "Альфа", "Song"),
        ];
        sort(&mut tracks);
        assert_eq!(
            tracks
                .iter()
                .map(|t| t.track.artist.as_str())
                .collect::<Vec<_>>(),
            ["Альфа", "еж", "Ель", "ёж", "Ёлка", "Жук", "якорь"]
        );
    }

    #[test]
    fn matching_artists_use_title_then_stable_id() {
        let mut tracks = vec![
            item(3, "BAND", "beta"),
            item(2, "band", "alpha"),
            item(1, "Band", "ALPHA"),
        ];
        sort(&mut tracks);
        assert_eq!(
            tracks
                .iter()
                .map(|t| t.track.id.clone())
                .collect::<Vec<_>>(),
            [
                format!("{:064x}", 1),
                format!("{:064x}", 2),
                format!("{:064x}", 3)
            ]
        );
    }

    #[test]
    fn leading_spaces_symbols_and_numbers_keep_the_artist_script() {
        let mut tracks = vec![
            item(1, "[zebra]", "Song"),
            item(2, "  Alpha  ", "Song"),
            item(3, "30 Seconds to Mars", "Song"),
            item(4, "(Бета)", "Song"),
        ];
        sort(&mut tracks);
        assert_eq!(
            tracks
                .iter()
                .map(|t| t.track.artist.as_str())
                .collect::<Vec<_>>(),
            ["30 Seconds to Mars", "  Alpha  ", "[zebra]", "(Бета)"]
        );
    }
}
