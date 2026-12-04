// Read matching records from the compiled dictionary inside a temporary library.
// The diagnostic uses undocumented CoreServices symbols to select a specific
// bundle and inspect every homograph. Installing and reading the bundle in
// Dictionary.app does not require these symbols.
#import <Foundation/Foundation.h>
#import <CoreServices/CoreServices.h>

extern CFSetRef DCSCopyAvailableDictionaries(void);
extern CFURLRef DCSDictionaryGetURL(DCSDictionaryRef dictionary);
extern CFArrayRef DCSCopyRecordsForSearchString(DCSDictionaryRef dictionary,
    CFStringRef word, CFIndex searchMode, CFIndex maximumResults);
extern CFStringRef DCSRecordCopyData(CFTypeRef record, CFIndex format);

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        if (argc != 2) return 2;
        NSURL *target = [NSURL fileURLWithPath:@(argv[1]) isDirectory:YES];
        NSSet *available = CFBridgingRelease(DCSCopyAvailableDictionaries());
        id selected = nil;
        for (id item in available) {
            NSURL *url = (__bridge NSURL *)DCSDictionaryGetURL((__bridge DCSDictionaryRef)item);
            if ([url.URLByResolvingSymlinksInPath.path
                    isEqualToString:target.URLByResolvingSymlinksInPath.path]) {
                selected = item;
                break;
            }
        }
        if (!selected) {
            fprintf(stderr, "Dictionary Services did not discover the bundle.\n");
            return 1;
        }
        char *line = NULL;
        size_t capacity = 0;
        ssize_t length;
        while ((length = getline(&line, &capacity, stdin)) > 0) {
            @autoreleasepool {
                NSData *data = [NSData dataWithBytes:line length:(NSUInteger)length];
                NSString *word = [NSJSONSerialization JSONObjectWithData:data
                    options:NSJSONReadingFragmentsAllowed error:nil];
                if (![word isKindOfClass:NSString.class]) return 2;
                NSArray *records = CFBridgingRelease(DCSCopyRecordsForSearchString(
                    (__bridge DCSDictionaryRef)selected, (__bridge CFStringRef)word, 0, 0));
                NSMutableArray *results = [NSMutableArray array];
                for (id record in records) {
                    NSString *html = CFBridgingRelease(DCSRecordCopyData((__bridge CFTypeRef)record, 1));
                    if (!html) return 1;
                    [results addObject:html];
                }
                NSData *json = [NSJSONSerialization dataWithJSONObject:results options:0 error:nil];
                if (!json) return 1;
                fwrite(json.bytes, 1, json.length, stdout);
                fputc('\n', stdout);
                fflush(stdout);
            }
        }
        free(line);
    }
    return 0;
}
