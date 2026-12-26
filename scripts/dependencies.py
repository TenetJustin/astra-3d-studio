"""Transitive stage inputs. Changing an asset does not erase the physical reference or device probe."""


def stages(brief):
    f=brief['files']
    graph={
        'reference': ([], [r['file'] for r in brief['references']]),
        'device': ([], []),
        'layout': (['reference','device'], [f['layout']]),
        'asset': (['layout'], [f['source'],f['audit'],*f['dependencies']]),
        'material': (['asset'], [f['neutral']]),
    }
    if 'motion' in brief:
        graph['motion']=(['asset'],[f['trace']])
    graph.update({
        'lighting': (['material']+(['motion'] if 'motion' in brief else []), [f['trial'],f['holdout']]),
        'pilot': (['lighting'],[]),
        'output': (['pilot'],[f['final'],*f['extras']]),
        'review': (['output'],[]),
    })
    if 'approver' in brief:
        graph['approval']=(['review'],[])
    return graph


def invalidated(brief, name):
    affected={name}
    for stage,(parents,_) in stages(brief).items():
        if affected.intersection(parents):
            affected.add(stage)
    return affected
