// Package config defines strongly-typed configuration structs and strict YAML decoders for VyOS.
package config

import (
	"bytes"
	"errors"
	"fmt"
	"io"

	"gopkg.in/yaml.v3"
)

// OrderedMap preserves YAML mapping insertion order so generated CLI output stays deterministic.
type OrderedMap[V any] struct {
	Keys   []string
	Values map[string]V
}

// Get returns the entry for key if present.
func (m OrderedMap[V]) Get(key string) (V, bool) {
	if m.Values == nil {
		var zero V
		return zero, false
	}
	value, ok := m.Values[key]
	return value, ok
}

// Set inserts or replaces a key while preserving first-seen key order.
func (m *OrderedMap[V]) Set(key string, value V) {
	if m.Values == nil {
		m.Values = make(map[string]V)
	}
	if _, exists := m.Values[key]; !exists {
		m.Keys = append(m.Keys, key)
	}
	m.Values[key] = value
}

// Len returns the number of entries in the map.
func (m OrderedMap[V]) Len() int {
	return len(m.Keys)
}

// UnmarshalYAML decodes a YAML mapping node in key order and enforces KnownFields on values.
func (m *OrderedMap[V]) UnmarshalYAML(node *yaml.Node) error {
	if node.Kind == yaml.AliasNode && node.Alias != nil {
		node = node.Alias
	}
	if node.Kind != yaml.MappingNode {
		return fmt.Errorf("expected YAML mapping, got node kind %d", node.Kind)
	}
	m.Keys = make([]string, 0, len(node.Content)/2)
	m.Values = make(map[string]V, len(node.Content)/2)

	for index := 0; index+1 < len(node.Content); index += 2 {
		keyNode := node.Content[index]
		valueNode := node.Content[index+1]
		var key string
		if err := keyNode.Decode(&key); err != nil {
			return fmt.Errorf("decoding mapping key: %w", err)
		}
		if _, dup := m.Values[key]; dup {
			return fmt.Errorf("duplicate YAML key %q", key)
		}
		var entry V
		if err := decodeStrictNode(valueNode, &entry); err != nil {
			return fmt.Errorf("key %q: %w", key, err)
		}
		m.Keys = append(m.Keys, key)
		m.Values[key] = entry
	}
	return nil
}

// FamilyString decodes either a plain YAML string or a strict {ipv4, ipv6} mapping.
type FamilyString struct {
	Scalar *string
	IPv4   *string
	IPv6   *string
}

// IsSet reports whether any value was specified.
func (f FamilyString) IsSet() bool {
	return f.Scalar != nil || f.IPv4 != nil || f.IPv6 != nil
}

// Resolve returns the value for the given address family ("ipv4" or "ipv6").
func (f FamilyString) Resolve(family string) (string, error) {
	if f.Scalar != nil {
		return *f.Scalar, nil
	}
	switch family {
	case "ipv4":
		if f.IPv4 == nil {
			return "", fmt.Errorf("missing 'ipv4' entry")
		}
		return *f.IPv4, nil
	case "ipv6":
		if f.IPv6 == nil {
			return "", fmt.Errorf("missing 'ipv6' entry")
		}
		return *f.IPv6, nil
	default:
		return "", fmt.Errorf("unsupported family %q", family)
	}
}

// UnmarshalYAML accepts a scalar string or a mapping with only ipv4/ipv6 keys.
func (f *FamilyString) UnmarshalYAML(node *yaml.Node) error {
	if node.Kind == yaml.AliasNode && node.Alias != nil {
		node = node.Alias
	}
	switch node.Kind {
	case yaml.ScalarNode:
		if node.Tag == "!!null" {
			return nil
		}
		var value string
		if err := node.Decode(&value); err != nil {
			return err
		}
		f.Scalar = &value
		return nil
	case yaml.MappingNode:
		if len(node.Content) == 0 {
			return fmt.Errorf("empty family mapping: expected 'ipv4' or 'ipv6'")
		}
		var fam struct {
			IPv4 *string `yaml:"ipv4"`
			IPv6 *string `yaml:"ipv6"`
		}
		if err := decodeStrictNode(node, &fam); err != nil {
			return fmt.Errorf("invalid family mapping: %w", err)
		}
		f.IPv4 = fam.IPv4
		f.IPv6 = fam.IPv6
		return nil
	default:
		return fmt.Errorf("expected string or {ipv4, ipv6} mapping, got YAML node kind %d", node.Kind)
	}
}

// PortSpec decodes either an integer port (53) or a string port list/range ("32768-60999").
type PortSpec struct {
	Value *string
}

// UnmarshalYAML decodes an integer or string scalar into PortSpec.
func (p *PortSpec) UnmarshalYAML(node *yaml.Node) error {
	if node.Kind == yaml.AliasNode && node.Alias != nil {
		node = node.Alias
	}
	if node.Kind != yaml.ScalarNode {
		return fmt.Errorf("expected scalar port number or range string, got YAML node kind %d", node.Kind)
	}
	if node.Tag == "!!null" {
		p.Value = nil
		return nil
	}
	var value string
	if err := node.Decode(&value); err != nil {
		return err
	}
	p.Value = &value
	return nil
}

func decodeStrictNode(node *yaml.Node, target any) error {
	if node.Kind == yaml.AliasNode && node.Alias != nil {
		node = node.Alias
	}
	var buf bytes.Buffer
	encoder := yaml.NewEncoder(&buf)
	if err := encoder.Encode(node); err != nil {
		return err
	}
	_ = encoder.Close()

	decoder := yaml.NewDecoder(&buf)
	decoder.KnownFields(true)
	err := decoder.Decode(target)
	if errors.Is(err, io.EOF) {
		return nil
	}
	return err
}

// DecodeStrictBytes unmarshals raw YAML bytes into target while rejecting unknown fields.
func DecodeStrictBytes[T any](raw []byte) (T, error) {
	var target T
	decoder := yaml.NewDecoder(bytes.NewReader(raw))
	decoder.KnownFields(true)
	err := decoder.Decode(&target)
	if err != nil && !errors.Is(err, io.EOF) {
		return target, err
	}
	return target, nil
}
