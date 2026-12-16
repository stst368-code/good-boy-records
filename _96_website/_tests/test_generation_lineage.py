from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from _gbr_generation_lineage import archive_rows, projection, public_lineage, rank_history


def take(identifier, minute, song='1', variant='1', cluster='Folk', style='Ballad', **fields):
    return {'recording_id': identifier, 'generation_id': identifier, 'song_key': 'older-song',
            'song_id': song, 'title': 'Fixture' if song in ('', '1') else 'Other song',
            'variant_id': variant, 'cluster': cluster, 'style': style,
            'generation_timestamp': f'2026-11-01T14:{minute:02}:00+00:00', **fields}


class TestGenerationLineage(unittest.TestCase):
    def test_nested_ranks_count_distinct_takes_in_recorded_order(self):
        rows = [take('a', 1), take('b', 2, song='2'), take('c', 3, variant='2'),
                take('d', 4, cluster='Rock'), take('e', 5, style='Traditional'),
                take('f', 6, cluster=' folk ', style='BALLAD', run_id='native'),
                take('f', 7, generation_id='copy'), take('g', 8, variant=''),
                take('older', 0, song='', variant=''), take('h', 9)]
        history = rank_history(reversed(rows), scope='studio', through='2026-11-15')
        self.assertEqual(history['f'], {'scope': 'studio', 'through': '2026-11-15', 'overall': 7,
                                        'song': 6, 'variant': 4, 'cluster': 3, 'style': 2})
        self.assertEqual(history['g']['song'], 7)
        self.assertNotIn('variant', history['g'])
        self.assertEqual(history['h']['overall'], 9)

    def test_resolves_public_id_or_both_seeds_without_revealing_private_rows(self):
        exact = 'abc123def4567890' + 'b'*48
        rows = [take(exact, 1), take('evidence', 2, audio_file='opus.flac', encoder_seed='5', sampler_seed='9')]
        tracks = [{'id': 'gbr-1-1-' + exact[:16]}, {'id': 'legacy-match'}, {'id': 'similar'},
                  {'id': 'private', 'visibility': 'hidden'}]
        old = [{'catalogue_id': 'legacy-match', 'audio_file': 'OPUS.flac', 'encoder_seed': 5, 'sampler_seed': 9},
               {'catalogue_id': 'similar', 'audio_file': 'opus.flac', 'encoder_seed': 6, 'sampler_seed': 9}]
        history = rank_history(rows, scope='archive', through='2026-11-15')
        report = public_lineage(tracks, rows, history, legacy_rows=old,
                                receipts=[{'release_id': 'private', 'recording_id': exact}])
        self.assertEqual(report, {tracks[0]['id']: history[exact], 'legacy-match': history['evidence']})
        self.assertNotIn('recording_id', projection({**history['evidence'], 'recording_id': 'private'}))

    def test_public_archive_links_old_song_keys_and_breaks_time_ties_consistently(self):
        stamp = '2026-11-15T12:00:00Z'
        rows = list(archive_rows({'generations': [
            {'id': 'b', 'title': 'Fixture', 'song_id': '13', 'variant_id': 1, 'version': 'Ballad', 'generation_timestamp': stamp},
            {'id': 'a', 'title': 'fixture', 'song_id': 'd'*64, 'generation_timestamp': stamp},
        ]}))
        history = rank_history(rows, scope='archive', through='2026-11-15')
        self.assertEqual(history['a']['overall'], 1)
        self.assertEqual(history['b']['song'], 2)
        self.assertEqual(history['b']['variant'], 1)
        self.assertNotIn('cluster', history['b'])
