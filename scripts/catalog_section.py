"""Choose a browse section without rewriting any imported class assertions."""
SOURCE_TYPES = {'KnowledgeGraph', 'Dataset', 'StructuredKnowledgeSource',
                'BenchmarkDataset', 'Database', 'Registry'}
CONCEPT_TYPES = {'ConceptualStructure', 'Ontology', 'ControlledVocabulary',
                 'Taxonomy', 'Thesaurus', 'CodeList', 'Schema'}
SOURCE_ROLES = {'indexedUsing', 'classifiedUsing', 'schematizedUsing'}


def section(item):
    types = set(item.get('types', ()))
    if not types & SOURCE_TYPES:
        return 'resources'
    if types & CONCEPT_TYPES and not any(
        SOURCE_ROLES.intersection(edge.get('relationships', ()))
        for edge in item.get('uses', ())
    ):
        return 'resources'
    return 'datasets'
