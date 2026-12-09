#!/usr/bin/env python3
"""Generate a Serilog overlay; preserve stock sinks and redact query strings globally."""
import copy
import json
import sys

HTTP_SOURCES = [
    'Microsoft.AspNetCore.Hosting.Diagnostics',
    'Microsoft.AspNetCore.Mvc.Infrastructure.ControllerActionInvoker',
    'Microsoft.AspNetCore.Routing.EndpointMiddleware',
]

def configuration(default, directory):
    result = copy.deepcopy(default)
    log = result['Serilog']
    log['Using'] = ['Serilog.Expressions', 'Serilog.Sinks.File', 'Serilog.Sinks.Async', 'Serilog.Sinks.Console']
    overrides = log['MinimumLevel'].setdefault('Override', {})
    overrides.update({source: 'Information' for source in HTTP_SOURCES})
    # Existing messages use structured QueryString; redact before *all* sinks.
    log['Enrich'] = list(log.get('Enrich', [])) + [
        {'Name': 'WithComputed', 'Args': {'propertyName': field, 'expression': "''"}}
        for field in ['QueryString', 'RequestQueryString']
    ]
    log['WriteTo'].append({'Name': 'Logger', 'Args': {'configureLogger': {
        'Filter': [{'Name': 'ByIncludingOnly', 'Args': {
            'expression': ' or '.join("SourceContext = '" + source + "'" for source in HTTP_SOURCES)}}],
        'WriteTo': [{'Name': 'File', 'Args': {
            'path': directory + '/http_.log',
            'rollingInterval': 'Day', 'retainedFileCountLimit': 5,
            'fileSizeLimitBytes': 25000000, 'rollOnFileSizeLimit': True,
            'outputTemplate': '{Timestamp:O} source={SourceContext} event={EventId} '
                              'request={RequestId} connection={ConnectionId} method={Method} path={Path} '
                              'status={StatusCode} elapsed_ms={ElapsedMilliseconds} action={ActionName}{NewLine}',
        }}],
    }}})
    return result

if __name__ == '__main__':
    print(json.dumps(configuration(json.load(open(sys.argv[1])), sys.argv[2]), indent=2))
