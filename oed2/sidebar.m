// Isolated diagnostics for the headword list and selected row used by Dictionary.app.
#import <Foundation/Foundation.h>
#import <CoreServices/CoreServices.h>

// These SPI are present on the supported macOS host. The dictionary itself
// uses Apple's standard bundle format and does not depend on this diagnostic.
#define SPI __attribute__((weak_import))
extern CFSetRef DCSCopyAvailableDictionaries(void) SPI;
extern CFURLRef DCSDictionaryGetURL(DCSDictionaryRef) SPI;
extern CFArrayRef DCSCopyRecordsForSearchString(DCSDictionaryRef, CFStringRef, CFIndex, CFIndex) SPI;
extern CFArrayRef DCSCreateHeadwordList(CFIndex, const CFArrayRef *, CFStringRef) SPI;
extern CFArrayRef DCSCopyRecordsWithHeadword(CFIndex, const CFArrayRef *, CFStringRef) SPI;
extern CFStringRef DCSRecordCopyData(CFTypeRef, CFIndex) SPI;

static NSString *compact(NSString *text) {
    NSArray *parts = [text.precomposedStringWithCanonicalMapping componentsSeparatedByCharactersInSet:
                      NSCharacterSet.whitespaceAndNewlineCharacterSet];
    return [parts componentsJoinedByString:@""];
}

static NSDictionary *article(id record, NSMapTable *cache) {
    NSDictionary *stored = [cache objectForKey:record];
    if (stored) return stored;
    NSString *html = CFBridgingRelease(DCSRecordCopyData((__bridge CFTypeRef)record, 1));
    NSError *error = nil;
    NSXMLDocument *doc = [[NSXMLDocument alloc] initWithXMLString:html
                         options:NSXMLNodeLoadExternalEntitiesNever | NSXMLNodePreserveWhitespace error:&error];
    NSXMLElement *entry = [doc nodesForXPath:@"//*[local-name()='entry']" error:&error].firstObject;
    NSString *ident = [entry attributeForName:@"id"].stringValue;
    if (!ident) {
        fprintf(stderr, "Dictionary Services returned an unreadable article: %s\n",
                error.localizedDescription.UTF8String ?: "no entry ID");
        exit(1);
    }
    stored = @{@"id": ident, @"text": compact(entry.stringValue ?: @"")};
    [cache setObject:stored forKey:record];
    return stored;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc < 4) return 2;
        if (!DCSCreateHeadwordList || !DCSCopyRecordsWithHeadword || !DCSCopyRecordsForSearchString ||
            !DCSDictionaryGetURL || !DCSCopyAvailableDictionaries || !DCSRecordCopyData) {
            fprintf(stderr, "This macOS version lacks the Dictionary sidebar diagnostic functions.\n");
            return 1;
        }
        NSString *path = [@(argv[1]) stringByResolvingSymlinksInPath];
        NSUInteger inspected = [@(argv[2]) integerValue];
        NSSet *all = CFBridgingRelease(DCSCopyAvailableDictionaries());
        DCSDictionaryRef dict = NULL;
        for (id item in all) {
            DCSDictionaryRef candidate = (__bridge DCSDictionaryRef)item;
            NSURL *url = (__bridge NSURL *)DCSDictionaryGetURL(candidate);
            if ([url.URLByResolvingSymlinksInPath.path isEqual:path]) { dict = candidate; break; }
        }
        if (!dict) { fprintf(stderr,"Dictionary Services could not discover this bundle.\n"); return 1; }
        NSMutableDictionary *report = [NSMutableDictionary dictionary];
        for (int i = 3; i < argc; ++i) { @autoreleasepool {
            NSString *word = @(argv[i]);
            CFStringRef query = (__bridge CFStringRef)word;
            // Method 1 is prefix, 0 exact. The app takes its prefix records
            // through these two additional calls to populate and select a row.
            NSArray *prefix = CFBridgingRelease(DCSCopyRecordsForSearchString(dict, query, 1, 0)) ?: @[];
            CFArrayRef group = (__bridge CFArrayRef)prefix;
            NSArray *titles = CFBridgingRelease(DCSCreateHeadwordList(1, &group, query)) ?: @[];
            NSMapTable *cache = [NSMapTable strongToStrongObjectsMapTable];
            NSMutableArray *rows = [NSMutableArray array];
            for (NSUInteger j = 0; j < MIN(inspected, titles.count); ++j) {
                NSString *title = titles[j];
                NSArray *matches = CFBridgingRelease(DCSCopyRecordsWithHeadword(
                    1, &group, (__bridge CFStringRef)title));
                NSMutableOrderedSet *ids = [NSMutableOrderedSet orderedSet];
                for (id r in matches) [ids addObject:article(r, cache)[@"id"]];
                [rows addObject:@{@"title":title, @"ids":ids.array}];
            }
            NSArray *exact = CFBridgingRelease(DCSCopyRecordsForSearchString(dict, query, 0, 0)) ?: @[];
            NSString *publicText = CFBridgingRelease(DCSCopyTextDefinition(dict, query,
                                 CFRangeMake(0, word.length))) ?: @"";
            NSString *normalized = compact(publicText);
            NSMutableOrderedSet *publicIDs = [NSMutableOrderedSet orderedSet];
            for (id r in exact) {
                NSDictionary *entry = article(r, cache);
                if (normalized.length && [normalized isEqual:entry[@"text"]]) [publicIDs addObject:entry[@"id"]];
            }
            report[word] = @{@"titles":titles, @"selected_rows":rows, @"public_matching_ids":publicIDs.array,
                             @"public_text":publicText, @"prefix_records":@(prefix.count)};
        }}
        NSData *json = [NSJSONSerialization dataWithJSONObject:report options:0 error:nil];
        if (!json) return 1;
        fwrite(json.bytes, 1, json.length, stdout);
    }
    return 0;
}
