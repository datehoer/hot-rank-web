"""Create the trial newsroom's automatic, unillustrated edition."""
import os

from . import continuity, gateway, pipeline
from .trial_source import freeze


def draft(folder, number, slot, archive):
    rows, cutoff = freeze(folder)
    previous, recent = continuity.history(continuity.published(archive, number, cutoff.date()))
    return pipeline.produce(rows, folder/'base', cutoff=cutoff, slot=slot, number=number,
                            previous=previous, recent=recent, count=32, reserves=12, limit=180,
                            workers=5, client=gateway.call, chooser=os.environ['PRESS_CHOOSER'],
                            ranker=os.getenv('PRESS_RANKER') or None,
                            fallback=os.environ['PRESS_CHOOSER_FALLBACK'], reviewer=os.environ['PRESS_REVIEWER'],
                            writer=os.environ['PRESS_WRITER'], routine=os.environ['PRESS_ROUTINE'],
                            brief=os.environ['PRESS_BRIEF'], finance='gpt-6.2-sol',
                            full_window=True, magazine=True)
